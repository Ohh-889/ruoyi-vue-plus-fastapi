"""ORM 语句的自动拼接：查询补租户条件，写入填租户和审计字段。

对应 RuoYi 的两个位置：`TenantLineInnerInterceptor` 给 SQL 补 tenant_id 条件，
`InjectionMetaObjectHandler` 在插入和更新时填审计字段。

监听器由下面两个 install 显式装，import 这个模块本身没有副作用——测试要能只装其中一个，
也要能一个都不装。

补条件靠 `with_loader_criteria`，覆盖 select、只选列、count、exists、join、关系加载，以及
ORM 的 update / delete；`session.get()` 拿别的租户的主键会返回 None。**不覆盖两种写法**：
`text()` 原生 SQL，和 Core 的 `insert()`（既不填租户也不拦），它们要自己带条件。

没有租户上下文时一个条件都不补，和 RuoYi 的 `ignoreTable` 在租户 id 为空时返回 true 一致。
代价是漏挂认证依赖的端点看得见所有租户的数据——挡住这一点的是接口上的 CurrentUserDep，
不是这里。

跨租户查询（平台级管理、对账）显式豁免，不要去掉监听器。单条语句挂在语句上，一个用例里
连着好几条就开个块，判据见 `core.tenant.cross_tenant` 的 docstring：

    stmt.execution_options(skip_tenant_filter=True)

    with cross_tenant():
        ...
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import event, inspect
from sqlalchemy.orm import ORMExecuteState, Session, UOWTransaction, with_loader_criteria

from app.core.tenant import get_current_tenant_id, is_cross_tenant
from app.infra.db.identity import get_current_operator
from app.infra.db.mixins import AuditMixin
from app.infra.db.tenant import CrossTenantWrite, TenantScoped


def install_tenant_scoping() -> None:
    """装上租户隔离。跟着 TENANT_ENABLED 走，单租户部署不装。"""
    _listen("do_orm_execute", _filter_by_tenant)
    _listen("before_flush", _fill_tenant_id)


def install_audit_filling() -> None:
    """装上审计字段填充。和租户开关无关：单租户部署一样要记谁建的、谁改的。"""
    _listen("before_flush", _fill_audit_columns)


def uninstall_orm_scoping() -> None:
    """把上面装的都卸掉。

    监听器挂在 Session 类上是全进程生效的，测试之间必须拆得干净，否则装过一次之后别的用例
    也开始被补条件。
    """
    for identifier, handler in (
        ("do_orm_execute", _filter_by_tenant),
        ("before_flush", _fill_tenant_id),
        ("before_flush", _fill_audit_columns),
    ):
        if event.contains(Session, identifier, handler):
            event.remove(Session, identifier, handler)


def _listen(identifier: str, handler: Any) -> None:
    """幂等注册。装两遍会让同一个条件补两次，SQL 里出现重复的 AND。"""
    if not event.contains(Session, identifier, handler):
        event.listen(Session, identifier, handler)


def _filter_by_tenant(state: ORMExecuteState) -> None:
    if state.execution_options.get("skip_tenant_filter", False) or is_cross_tenant():
        return
    # 延迟列加载不补：那是给一个已经查出来的对象补某个属性，补了条件它会查不到自己。
    # 关系加载也不补：条件已经由 propagate_to_loaders 从原查询传过来了。
    if state.is_column_load or state.is_relationship_load:
        return
    if not (state.is_select or state.is_update or state.is_delete):
        return

    tenant_id = get_current_tenant_id()
    if tenant_id is None:
        return

    state.statement = state.statement.options(
        with_loader_criteria(
            TenantScoped,
            # 闭包里的 tenant_id 被 SQLAlchemy 当成绑定参数追踪，换个租户会重新绑值，
            # 不会把第一次那个租户缓存进编译好的语句里。
            lambda cls: cls.tenant_id == tenant_id,
            # 别名也要补，否则自连接和子查询里的那一份是裸的。
            include_aliases=True,
        )
    )


def _fill_tenant_id(session: Session, flush_context: UOWTransaction, instances: Any) -> None:
    tenant_id = get_current_tenant_id()

    for obj in session.new:
        if not isinstance(obj, TenantScoped):
            continue
        if tenant_id is None:
            # 注册这类写入发生在拿到身份之前，租户由用例自己传。这里放行，落库时由列的
            # server_default 兜底。
            continue
        if obj.tenant_id is None:
            obj.tenant_id = tenant_id
        elif obj.tenant_id != tenant_id:
            raise CrossTenantWrite(f"当前租户是 {tenant_id}，不能创建属于 {obj.tenant_id} 的数据")

    for obj in session.dirty:
        if not isinstance(obj, TenantScoped):
            continue
        # raiseerr 要显式传：省略的话 inspect 的重载会挑中返回 Optional 的那条
        if inspect(obj, raiseerr=True).attrs.tenant_id.history.has_changes():
            # 没有租户上下文时也拦。改归属是数据搬家，要做就走迁移脚本里的 Core update，
            # 别让它混在业务用例里发生。
            raise CrossTenantWrite("数据的所属租户不能改")


def _fill_audit_columns(session: Session, flush_context: UOWTransaction, instances: Any) -> None:
    operator = get_current_operator()
    if operator is None:
        return

    for obj in session.new:
        if not isinstance(obj, AuditMixin):
            continue
        # 已经有值就不动：数据导入要保留原始的创建人，覆盖掉就再也找不回来了。
        if obj.create_by is None:
            obj.create_by = operator.user_id
        if obj.create_dept is None:
            obj.create_dept = operator.dept_id
        if obj.update_by is None:
            obj.update_by = operator.user_id

    for obj in session.dirty:
        # 更新时无条件覆盖，这一列问的是"最后一次是谁改的"。
        # is_modified 挡掉只是被加载进会话、并没有真改动的对象，否则它们会因为这一列被写脏。
        if isinstance(obj, AuditMixin) and session.is_modified(obj, include_collections=False):
            obj.update_by = operator.user_id
