"""装配：把两个 service 需要的东西接上。全模块唯一一处。

两个 service 各自拿到自己的仓储，也都拿到对方那张表的仓储和同一份缓存：字典类型改名要改数据
行上的冗余列，字典数据写入要先确认类型建过，两条写入路径又都得让缓存失效。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.api.deps import RedisDep, SessionDep
from app.modules.dict.api.labels import DictLabels, load_dict_labels
from app.modules.dict.cache import DictCache
from app.modules.dict.repository import DictDataRepository, DictTypeRepository
from app.modules.dict.service import DictDataService, DictTypeService


def get_dict_type_service(session: SessionDep, redis: RedisDep) -> DictTypeService:
    # service 和仓储共用这一个会话对象，事务边界因此落在用例上
    return DictTypeService(
        session, DictTypeRepository(session), DictDataRepository(session), DictCache(redis)
    )


def get_dict_data_service(session: SessionDep, redis: RedisDep) -> DictDataService:
    return DictDataService(
        session, DictDataRepository(session), DictTypeRepository(session), DictCache(redis)
    )


DictTypeServiceDep = Annotated[DictTypeService, Depends(get_dict_type_service)]
DictDataServiceDep = Annotated[DictDataService, Depends(get_dict_data_service)]


async def get_dict_labels(dicts: DictDataServiceDep) -> DictLabels:
    return await load_dict_labels(dicts)


DictLabelsDep = Annotated[DictLabels, Depends(get_dict_labels)]
