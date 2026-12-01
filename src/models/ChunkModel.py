from bson.objectid import ObjectId
from sqlalchemy import delete, func
from sqlalchemy.future import select

from .BaseDataModel import BaseDataModel
from .db_schemes import DataChunk


class ChunkModel(BaseDataModel):

    def __init__(self, db_client: object):
        super().__init__(db_client=db_client)
        self.db_client = db_client

    @classmethod
    async def create_instance(cls, db_client: object):
        instance = cls(db_client)
        return instance

    async def create_chunk(self, chunk: DataChunk):

        async with self.db_client() as session:
            async with session.begin():
                session.add(chunk)
            await session.commit()
            await session.refresh(chunk)
        return chunk

    async def get_chunk(self, chunk_id: str):

        async with self.db_client() as session:
            result = await session.execute(
                select(DataChunk).where(DataChunk.chunk_id == chunk_id)
            )
            chunk = result.scalar_one_or_none()
        return chunk

    async def insert_many_chunks(self, chunks: list, batch_size: int = 100):

        async with self.db_client() as session:
            async with session.begin():
                for i in range(0, len(chunks), batch_size):
                    batch = chunks[i : i + batch_size]
                    session.add_all(batch)
            await session.commit()
        return len(chunks)

    async def delete_chunks_by_project_id(self, project_id: ObjectId):
        async with self.db_client() as session:
            stmt = delete(DataChunk).where(DataChunk.chunk_project_id == project_id)
            result = await session.execute(stmt)
            await session.commit()
        return result.rowcount

    async def get_poject_chunks(
        self, project_id: ObjectId, page_no: int = 1, page_size: int = 50
    ):
        async with self.db_client() as session:
            stmt = (
                select(DataChunk)
                .where(DataChunk.chunk_project_id == project_id)
                .offset((page_no - 1) * page_size)
                .limit(page_size)
            )
            result = await session.execute(stmt)
            records = result.scalars().all()
        return records

    async def get_total_chunks_count(self, project_id: ObjectId):
        total_count = 0
        async with self.db_client() as session:
            count_sql = select(func.count(DataChunk.chunk_id)).where(
                DataChunk.chunk_project_id == project_id
            )
            records_count = await session.execute(count_sql)
            total_count = records_count.scalar()

        return total_count

    async def lexical_matches(self, project_id: int, query: str, limit: int):
        # The simple dictionary retains version numbers and multilingual terms.
        # plainto_tsquery requires every term. Use individually bound terms so
        # partial matches (including exact version identifiers) contribute.
        tokens = list(dict.fromkeys(query.casefold().split()))[:32]
        if not tokens:
            return []
        from sqlalchemy import literal_column, or_

        dictionary = literal_column("'simple'::regconfig")
        document = func.to_tsvector(dictionary, DataChunk.chunk_text)
        terms = [func.plainto_tsquery(dictionary, token) for token in tokens]
        score = sum(func.ts_rank_cd(document, term) for term in terms)
        statement = (select(DataChunk.chunk_text, score.label("score"))
                     .where(DataChunk.chunk_project_id == project_id,
                            or_(*(document.op("@@")(term) for term in terms)))
                     .order_by(score.desc(), DataChunk.chunk_id).limit(limit))
        async with self.db_client() as session:
            return (await session.execute(statement)).all()
