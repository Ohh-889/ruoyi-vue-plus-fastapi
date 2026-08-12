"""通知公告模块使用的固定取值。"""

from __future__ import annotations

from enum import StrEnum


class NoticePerm(StrEnum):
    """本模块各接口要求的权限标识。取值逐字对齐 RuoYi `SysNoticeController` 上的注解。

    声明在自己模块里，不建全局权限码表：一张列着所有模块所有权限的表会变成谁都不敢删的
    文件，还把各模块的发版绑死。

    端点引常量不写字面量。同一个码同时存在于这里、`sys_menu.perms` 和前端三处，写字面量
    意味着改一处另外两处静默失配，症状是按钮永远点不动而没有任何报错。
    """

    LIST = "system:notice:list"
    QUERY = "system:notice:query"
    ADD = "system:notice:add"
    EDIT = "system:notice:edit"
    REMOVE = "system:notice:remove"


class NoticeType(StrEnum):
    """公告类型。取值和字典 sys_notice_type 一致，改动要连字典数据一起改。"""

    NOTIFICATION = "1"
    ANNOUNCEMENT = "2"


# 新增公告时推给在线用户的那句话里用的类型名。RuoYi 是查字典表 sys_notice_type 拿的，这里写死：
# 为一句推送文案去查一次字典，等于让公告的写入路径挂上字典模块和一次 redis 读。真要改文案的人
# 会先找到这里。接口回给前端的仍然只有类型码。
NOTICE_TYPE_LABELS = {
    NoticeType.NOTIFICATION: "通知",
    NoticeType.ANNOUNCEMENT: "公告",
}

# 新公告推送在实时协议上的类型，前端按它决定渲染成什么。跨仓库契约，改一个字两边要一起发版。
NOTICE_PUBLISHED = "notice.announcement.published"


class NoticeStatus(StrEnum):
    """公告状态。取值范围和 `Status` 一样，含义不同：这里是正常/关闭，不是启用/停用。

    关闭的公告仍留在列表里，只是不再对外展示。
    """

    NORMAL = "0"
    CLOSED = "1"


# 长度上限和建表时的列宽一致，改一个要两处一起改。
NOTICE_TITLE_MAX_LENGTH = 50
REMARK_MAX_LENGTH = 255

# 按创建人筛选时收的账号名长度。自己声明一份，不 import 用户模块的常量：那是它对自己那张表的
# 约定，跟着它变等于把两个模块的发版绑死。这里只是个防御性上限，比对方宽也不影响结果。
CREATE_BY_NAME_MAX_LENGTH = 64

# 公告正文的上限。列是 LONGTEXT，存得下 4GB，但接口不该收：一次请求就能把内存和带宽吃满，
# 而正常公告不会有这么长。65535 是 MySQL TEXT 的容量，超过它的内容该走附件。
NOTICE_CONTENT_MAX_LENGTH = 65535
