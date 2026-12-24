"""配置中心：把 .env 里的字符串变成带类型、可校验的配置对象。

为什么要单独做这一层？
1. 代码里不允许出现硬编码的数据库口令与密钥（AGENT.md 第 7 条），
   一经 .env 注入，代码本身就可以安全地提交进 git。
2. 配置缺失、端口写成字符串等情况要在"启动那一刻"就报错（fail fast），
   而不是等到某次查询才抛出一个看不懂的异常。
3. 同一份代码要能跑在开发机、答辩机等不同环境，差别只在 .env，不在代码。
"""

from functools import lru_cache
from pathlib import Path
from urllib.parse import quote_plus

from pydantic_settings import BaseSettings, SettingsConfigDict

# __file__ 是本文件路径 …/backend/app/core/config.py
# parents[0]=core  parents[1]=app  parents[2]=backend
# 用绝对路径而不是 ".env" 相对路径：相对路径依赖进程启动目录，
# 从 backend 启动和从仓库根启动会读到不同的文件，这是很常见的坑。
BACKEND_DIR = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_DIR.parent


class Settings(BaseSettings):
    """全部配置项的唯一定义处。

    字段名小写、环境变量大写，靠 case_sensitive=False 对上：
    字段 db_host ←→ .env 里的 DB_HOST。
    """

    model_config = SettingsConfigDict(
        # 按从左到右的顺序加载，**后面**的文件优先级更高。
        # 仓库根 .env 是当前实际使用的一份；backend/.env 用来做个别覆盖。
        env_file=(PROJECT_ROOT / ".env", BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",  # .env 里多出来的键（例如以后加的前端变量）不当作错误
    )

    # ---------- 应用 ----------
    app_name: str = "药品批次购销与质量追溯管理系统"
    app_env: str = "dev"  # dev / prod，用于区分调试行为
    api_prefix: str = "/api/v1"

    # ---------- 数据库 ----------
    # 没有写默认值 = 必填项，缺失时 pydantic 会直接抛 ValidationError，
    # 启动即失败，比"连上了空库"更容易发现。
    db_host: str
    db_port: int = 3306
    db_user: str
    db_password: str
    db_name: str
    db_echo: bool = False  # True 时打印每条 SQL，排查问题时临时打开

    # ---------- 安全 ----------
    jwt_secret: str  # 签发令牌的密钥，泄露等于任何人都能伪造身份
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 480  # 8 小时，够一个班次使用

    @property
    def database_url(self) -> str:
        """拼出 SQLAlchemy 使用的连接串。

        故意用 @property 而不是普通字段：属性不会进 model_dump()，
        日志里打印配置时就不会顺手把口令带出去。
        """
        # quote_plus：口令里若含 @ : / % 等字符，直接拼进 URL 会被解析成别的东西
        # 例如口令是 p@ss，不转义会变成 "用户:p@ss@主机"，主机就被解析错了
        password = quote_plus(self.db_password)
        return (
            f"mysql+pymysql://{self.db_user}:{password}"
            f"@{self.db_host}:{self.db_port}/{self.db_name}?charset=utf8mb4"
        )

    def describe(self) -> str:
        """返回可安全打印的配置摘要，供启动日志与自检使用（口令只留位数）。"""
        return (
            f"app_env={self.app_env} db={self.db_user}@{self.db_host}:{self.db_port}"
            f"/{self.db_name} password_len={len(self.db_password)}"
        )


@lru_cache
def get_settings() -> Settings:
    """全局单例：.env 只解析一次，之后复用同一个对象。

    用函数取而不是模块级常量，好处是测试里可以 get_settings.cache_clear()
    重新加载，也能在需要时替换实现。
    """
    return Settings()
