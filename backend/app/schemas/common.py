"""通用出入参：所有接口共用的东西。"""

from typing import Literal

from fastapi import Query
from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    """所有写模型（Create / Update）的父类：拒绝未知字段。

    extra="forbid" 的意义：前端多传一个拼错的字段（比如驼峰 userName）
    会立刻报 1001，而不是被静默忽略、让人对着"改了没生效"排查半天。
    """

    model_config = ConfigDict(extra="forbid")


class OutModel(BaseModel):
    """所有出参的父类：允许从 ORM 对象直接构造。

    出参只声明该露的字段，ORM 上多出来的内部属性（口令散列、内部状态位）
    一个都出不去，这是 schema 层存在的主要理由。
    """

    model_config = ConfigDict(from_attributes=True)


class PageQuery:
    """分页 + 关键字查询参数。

    写成类而不是每个路由重复三个 `Query(...)`：
    1. 默认值与上限（20 / 200）只改一处，所有列表口径一致；
    2. 路由签名变成 `q: PageQuery = Depends()`，一眼看出这是分页接口；
    3. 校验失败时 FastAPI 自动报 422，再经全局处理器变成 1001，
       不用在每个路由里手写 if。

    注意这里是**普通类**不是 Pydantic 模型：依赖注入靠 `__init__` 的签名，
    FastAPI 会把每个带 Query 的参数当成 URL 查询参数。
    """

    def __init__(
        self,
        page: int = Query(1, ge=1, description="页码，从 1 开始"),
        page_size: int = Query(20, ge=1, le=200, description="每页条数，上限 200"),
        keyword: str | None = Query(None, max_length=50, description="关键字，匹配编码或名称"),
    ) -> None:
        self.page = page
        self.page_size = page_size
        self.keyword = keyword


class StatusIn(BaseModel):
    """启用/停用入参。

    用 Literal[0, 1] 而不是 int + ge/le：错误提示会直接列出允许值
    "Input should be 0 or 1"，比 "must be <= 1" 清楚。
    """

    status: Literal[0, 1] = Field(..., description="1 启用 0 停用")
