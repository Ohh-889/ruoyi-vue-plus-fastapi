"""岗位模块使用的固定取值。"""

from __future__ import annotations

# 长度上限和建表时的列宽一致，改一个要两处一起改。
POST_CODE_MAX_LENGTH = 64
POST_NAME_MAX_LENGTH = 50
POST_CATEGORY_MAX_LENGTH = 100
REMARK_MAX_LENGTH = 500

# 下拉框一次最多按多少个岗位 id 查。上限是防御性的：这个参数由前端拼，拼错了会变成一条
# 几千个 id 的 IN。
MAX_OPTION_IDS = 100

# 导出时一次取多少行。取大了这一页的实体和转换结果同时压在内存里，取小了往返次数上去。
EXPORT_PAGE_SIZE = 500
