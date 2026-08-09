"""装配：把租户管理的写用例需要的东西接上。

只有本模块的路由用得着，所以放这里而不是模块根上的 `dependencies.py`（那里放的是别的模块也
要拿的读侧入口）。

开通一家租户要跨五个上下文，这里 import 的是它们各自摆在模块根上的窄入口
（`<模块>/provisioning.py`），不是它们的 `service.py` 或 `api/`：那几个 service 的装配绕来
绕去最后会绕回 tenant，成环之后测试里连对象都构造不出来。

字典和参数的模板从哪家租户复制由 `DEFAULT_TENANT_ID` 定死，没做成配置项：初始化脚本灌数据的
就是这一家，改它等于让新租户从一家业务租户那里继承数据。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.api.deps import SessionDep
from app.core.tenant import DEFAULT_TENANT_ID
from app.modules.config.provisioning import ConfigProvisioningDep
from app.modules.dept.provisioning import DeptProvisioningDep
from app.modules.dict.dependencies import DictDataServiceDep
from app.modules.dict.provisioning import DictProvisioningDep
from app.modules.role.provisioning import RoleProvisioningDep
from app.modules.tenant.api.labels import TenantLabels, load_tenant_labels
from app.modules.tenant.provisioning import TenantProvisioner
from app.modules.tenant.repository import TenantPackageRepository, TenantRepository
from app.modules.tenant.service import TenantAdminService, TenantPackageService
from app.modules.user.provisioning import UserProvisioningDep


def get_tenant_provisioner(
    depts: DeptProvisioningDep,
    roles: RoleProvisioningDep,
    users: UserProvisioningDep,
    dicts: DictProvisioningDep,
    configs: ConfigProvisioningDep,
) -> TenantProvisioner:
    return TenantProvisioner(
        depts, roles, users, dicts, configs, source_tenant_id=DEFAULT_TENANT_ID
    )


def get_tenant_admin_service(
    session: SessionDep,
    provisioner: Annotated[TenantProvisioner, Depends(get_tenant_provisioner)],
    roles: RoleProvisioningDep,
) -> TenantAdminService:
    # 五个上下文的入口和这个 service 共用同一个会话对象，事务边界因此落在用例上：开通中途
    # 失败会连租户行一起回滚，不会留下一家建了一半、谁都进不去的租户。
    return TenantAdminService(
        session,
        TenantRepository(session),
        TenantPackageRepository(session),
        provisioner,
        roles,
    )


TenantAdminServiceDep = Annotated[TenantAdminService, Depends(get_tenant_admin_service)]


def get_tenant_package_service(session: SessionDep) -> TenantPackageService:
    # 租户仓储只用来问"这个套餐还有没有租户在用"，删套餐前要过那一道。
    return TenantPackageService(
        session, TenantPackageRepository(session), TenantRepository(session)
    )


TenantPackageServiceDep = Annotated[TenantPackageService, Depends(get_tenant_package_service)]


async def get_tenant_labels(dicts: DictDataServiceDep) -> TenantLabels:
    return await load_tenant_labels(dicts)


TenantLabelsDep = Annotated[TenantLabels, Depends(get_tenant_labels)]
