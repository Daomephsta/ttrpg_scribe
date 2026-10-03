import json
import logging
import os
import re
from collections import defaultdict
from collections.abc import Generator, Iterable
from pathlib import Path
from typing import Any, Literal, cast, overload, override

import plyvel
import pymongo
import pymongo.errors
from pymongo import IndexModel, InsertOne, MongoClient, UpdateOne
from pymongo.database import Database
from pymongo.synchronous.collection import _WriteOp
from rich.progress import Progress
from slugify import slugify

from ttrpg_scribe import pf2e_compendium
from ttrpg_scribe.pf2e_compendium import foundry
from ttrpg_scribe.pf2e_compendium.foundry import mongo_server

Document = dict[str, Any]
client: MongoClient[Document]
db: Database[Document]
_LOGGER = logging.getLogger(__name__)


@overload
def get_document(collection: str, doc_id: str, id_type: Literal['path', 'uuid'], optional: bool
                 ) -> Document | None:
    ...


@overload
def get_document(collection: str, doc_id: str) -> Document:
    ...


@overload
def get_document(collection: str, doc_id: str, id_type: Literal['path', 'uuid']) -> Document:
    ...


def get_document(collection: str, doc_id: str, id_type: Literal['path', 'uuid'] = 'path',
                 optional=False) -> Document | None:
    id_key: str = '_id' if id_type == 'path' else 'foundry_id'
    doc = db[collection].find_one({id_key: doc_id})
    if not optional and doc is None:
        raise KeyError(f'{doc_id} not found in {collection}')
    return doc


def get_collection_names() -> list[str]:
    return db.list_collection_names(filter={
        # Filter out system collections and views
        'name': {'$regex': r'^(?!system\.)'}, 'type': 'collection'})


def get_pack_names(doc_type: str) -> list[str]:
    return db[doc_type].distinct('path.pack')


def get_pack_content(doc_type: str, pack: str, subpath: str):
    return db[doc_type].find({'path.pack': pack, 'path.subpath': subpath}, {'name': True})


def get_pack_subpaths(doc_type: str, pack: str):
    return db[doc_type].distinct('path.subpath', {'path.pack': pack, 'path.subpath': {'$ne': ''}})


def get_collection_content(name: str):
    return db[name].find()


def unionOf(collections: list[str]):
    yield {'$documents': []}
    for c in collections:
        yield {
            '$unionWith': {
                'coll': c,
                'pipeline': [{'$addFields': {'doc_type': c}}]
            }
        }


def bulk_write(ops: Iterable[_WriteOp], context: str):
    ops = list(ops)  # Resolve before submitting
    if len(ops) == 0:
        return
    _LOGGER.info(f'Submitting bulk write for {context}')
    try:
        result = client.bulk_write(ops)
        _LOGGER.info(f'Inserted: {result.inserted_count} Upserted: {result.upserted_count} '
              f'Modified: {result.modified_count} Deleted: {result.deleted_count}')
    except pymongo.errors.ClientBulkWriteException as ex:
        _LOGGER.error(f'{type(ex).__name__} {json.dumps(ex.details, indent=2, default=repr)}')


def _purge_world_content():
    for collection in get_collection_names():
        yield pymongo.DeleteMany({'volatile': True}, namespace=f'pf2e.{collection}')


def _open_db(path: Path) -> plyvel.DB:
    return plyvel.DB(path.as_posix())


def _db_iter(level_db: plyvel.DB) -> Generator[tuple[str, Any], None, None]:
    for key, doc in cast(Iterable[tuple[bytes, bytes]], level_db):
        yield key.decode(), json.loads(doc)


def _resolve_folder_paths(folder_docs: Iterable[Document]) -> dict[str, str]:
    folders_by_id: dict[str, Document] = {doc['_id']: doc for doc in folder_docs}

    def resolve_folder_path(doc: Document) -> str:
        segments = [doc['name']]
        while doc['folder'] is not None:
            doc = folders_by_id[doc['folder']]
            segments.insert(0, doc['name'])
        return '/'.join(segments)
    return {key: resolve_folder_path(doc) for key, doc in folders_by_id.items()}


def _import_db_from_path(db_path: Path, id_root: str, folder_paths: dict[str, str]
                         ) -> Generator[InsertOne[Document], None, None]:
    return _import_db(_open_db(db_path), id_root, folder_paths)


def _import_db(db: plyvel.DB, id_root: str, folder_paths: dict[str, str]
               ) -> Generator[InsertOne[Document], None, None]:
    from ttrpg_scribe.pf2e_compendium.actor.adjustments import (
        Adjuster, CreatureAdjuster, HazardAdjuster)
    IGNORED = {None, 'army', 'campaignFeature', 'character', 'familiar', 'script'}

    def resolve_id(db: plyvel.DB, prefix: str, content_id: str):
        return json.loads(db.get(f'!{prefix}!{content_id}'.encode()))

    def resolve_id_list(db: plyvel.DB, prefix: str,
                        parent_id: str, content_ids: list[str]):
        return [resolve_id(db, prefix, f'{parent_id}.{content_id}')
                for content_id in content_ids]

    def resolve_nested_documents(db: plyvel.DB, doc: Document):
        match doc['type']:
            case 'npc' | 'hazard' | 'vehicle':
                doc['items'] = resolve_id_list(db, 'actors.items',
                                               doc['_id'], doc['items'])

    class PF2ActorDocAdjuster(Adjuster[Document]):
        @property
        @override
        def name(self) -> str:
            return self.obj['name']

        @name.setter
        def name(self, name: str):
            self.obj['name'] = name

        @property
        @override
        def level(self) -> int:
            return self.obj['system']['details']['level']['value']

        @level.setter
        def level(self, level: int):
            self.obj['system']['details']['level']['value'] = level

        @override
        def ac(self, delta: int):
            self.obj['system']['attributes']['ac']['value'] += delta

        @override
        def dcs(self, delta: int):
            for item in self.obj['items']:
                if 'description' not in item['system']:
                    continue
                item['system']['description']['value'] = re.sub(
                    r'([AD]C) (\d+)',
                    lambda match: f'{match[1]} {int(match[2]) + delta}',
                    item['system']['description']['value']
                )

        @override
        def saves(self, delta: int):
            self.obj['system']['saves'] = {
                save: data | {'value': data['value'] + delta}
                for save, data in self.obj['system']['saves'].items()
                if data['value'] is not None
            }

        @override
        def max_hp(self, delta: int):
            self.obj['system']['attributes']['hp']['max'] += delta
            self.obj['system']['attributes']['hp']['value'] += delta

        @override
        def damaging_actions(self, attack_delta: int, damage_delta: int):
            def with_delta(formula: str, delta: int):
                if formula.isnumeric():
                    return str(int(formula) + delta)
                else:
                    return f'{formula}{damage_delta:+d}'

            for item in self.obj['items']:
                if item['type'] not in ['melee', 'spell']:
                    continue
                if 'bonus' in item['system']:
                    item['system']['bonus']['value'] += attack_delta
                for damage_roll in item['system'].get('damageRolls', {}).values():
                    damage_roll['damage'] = with_delta(damage_roll['damage'], damage_delta)
                for damage in item['system'].get('damage', {}).values():
                    damage['formula'] = with_delta(damage['formula'], damage_delta)

    class PF2CreatureDocAdjuster(PF2ActorDocAdjuster, CreatureAdjuster[Document]):
        @override
        def perception(self, delta: int):
            self.obj['system']['perception']['mod'] += delta

        @override
        def skills(self, delta: int):
            for skill in self.obj['system']['skills'].values():
                skill['base'] += delta
                for special in skill.get('special', []):
                    special['base'] += delta

        @override
        def spellcasting(self, attack_delta: int, dc_delta: int):
            for item in self.obj['items']:
                if item['type'] != 'spellcastingEntry':
                    continue
                item['system']['spelldc']['value'] += attack_delta
                item['system']['spelldc']['dc'] += dc_delta

    class PF2HazardDocAdjuster(PF2ActorDocAdjuster, HazardAdjuster[Document]):
        @override
        def stealth(self, delta: int):
            self.obj['system']['attributes']['stealth']['value'] += delta

    def adjust_doc(doc: Document, doc_type: str):
        adjustment = doc.get('system', {}).get('attributes', {}).pop('adjustment', None)
        if adjustment in [None, '']:
            return doc
        match doc_type:
            case 'npc':
                adjuster = PF2CreatureDocAdjuster(doc)
            case 'hazard':
                adjuster = PF2HazardDocAdjuster(doc)
            case _:
                raise ValueError(f'No adjuster for {doc_type}')
        match adjustment:
            case 'elite':
                return adjuster.elite(rename=False)
            case 'weak':
                return adjuster.weak(rename=False)
            case _:
                raise ValueError(f'Unknown adjustment {adjustment}')

    def import_doc(doc_id: str, doc: Document):
        TYPE_TO_COLL: dict[str, str] = {t: 'equipment' for t in
                        ['armor', 'backpack', 'consumable', 'kit', 'shield', 'treasure', 'weapon']}
        doc_type: str = doc['type']
        assert isinstance(doc_type, str)
        doc = adjust_doc(doc, doc_type)
        collection = TYPE_TO_COLL.get(doc_type, doc_type)
        doc['_id'], doc['foundry_id'] = doc_id, doc['_id']
        doc['base_name'] = doc['name'] if ' (' not in doc['name'] else doc['name'][:doc['name'].find(' (')]
        doc['path'] = {}
        [doc['path']['pack'], *subfolders, doc['path']['stem']] = doc_id.split('/')
        doc['path']['subpath'] = '/'.join(subfolders)
        return pymongo.InsertOne(doc, namespace=f'pf2e.{collection}')

    with db:
        for key, doc in _db_iter(db):
            if not isinstance(doc, dict) or doc.get('type') in IGNORED:
                continue
            doc = cast(dict[str, Any], doc)
            try:
                _, kind, _ = key.split('!')
                if kind == 'folders' or '.' in kind:
                    continue  # Ignore nested documents and folders
                resolve_nested_documents(db, doc)
                id_parts: list[str] = [id_root, doc['name']]
                if (folder := folder_paths.get(doc.get('folder', ''))) is not None:
                    id_parts = [id_root, *folder.split('/'), doc['name']]
                yield import_doc(doc_id='/'.join(map(slugify, id_parts)), doc=doc)
            except Exception as e:
                e.add_note(f'{doc['name']=}')
                raise e


def load_world_content(world: Path):
    with _open_db(world/'data/folders') as folders_db:
        folder_paths = _resolve_folder_paths(doc for _, doc in _db_iter(folders_db))

    def build_ops_batch():
        # Purge existing data
        yield from _purge_world_content()
        # Load data
        for content_type in (world/'data').iterdir():
            if content_type.stem not in ['actors', 'items']:
                continue
            yield from _import_db_from_path(content_type, world.stem, folder_paths)

    bulk_write(build_ops_batch(), 'world content')


def initialise(port: int):
    global client, db
    client = MongoClient(mongo_server.IP, port, timeoutMS=5000)
    db = client.pf2e

    if (world := os.environ.get('PF2E_COMPENDIUM_FOUNDRY_WORLD')) is not None:
        load_world_content(Path(world))
    else:
        bulk_write(_purge_world_content(), 'world content purge')

    def art_paths(suffixes: set[str]):
        art_dir = pf2e_compendium.data_dir/'art'
        # (collection, base name) -> art
        art = defaultdict(list)
        for path in art_dir.glob(f'**/*.*', recurse_symlinks=True):
            if path.suffix not in suffixes:
                continue
            path = path.relative_to(art_dir)
            collection = path.parts[0]
            art[collection, path.stem].append(path.as_posix())
        for (collection, base_name), paths in art.items():
            yield pymongo.UpdateMany(
                {'base_name': base_name},
                {'$set': {'art': paths}},
                namespace=f'pf2e.{collection}')

    bulk_write(art_paths({'.png', '.webp'}), 'art paths')

def update(progress: Progress):
    client.drop_database('pf2e')

    def foundry_data_ops():
        packs: list = foundry.system_data('packs')
        with progress:
            task = progress.add_task('Loading packs', total=len(packs), subdesc='')
            for pack in packs:
                progress.update(task, subdesc=pack['name'])
                with _open_db(foundry.pf2e_dir/pack['path']) as content_db:
                    folder_paths = _resolve_folder_paths(doc for key, doc in _db_iter(content_db)
                                                         if '!folders!' in key)
                    yield from _import_db(content_db, pack['name'], folder_paths)
                progress.advance(task)
            progress.update(task, subdesc='')

    def aon_data_ops():
        path = pf2e_compendium.data_dir/'archives_of_nethys/creature_families.json'
        if path.exists():
            with path.open() as file:
                families = json.load(file)
            for family in families:
                query = {'name': family['name']}
                # Rulebook sources should override non-rulebook
                if 'Rulebooks' not in family['source_category']:
                    query['family'] = {'$exists': False}
                yield UpdateOne(query, {'$set': {'family': family['creature_family']}}, namespace='pf2e.npc')

    bulk_write(foundry_data_ops(), 'Foundry data')
    bulk_write(aon_data_ops(), 'AoN data')

    for name in db.list_collection_names():
        db[name].create_indexes([
            IndexModel('foundry_id'),
            IndexModel('path.pack'),
            IndexModel('path.subpath'),
            IndexModel('name'),
            IndexModel('base_name'),
        ])

    [base, *rest] = db.list_collection_names()
    db.command('create', 'all', viewOn=base, pipeline=[{'$unionWith': c} for c in rest])
