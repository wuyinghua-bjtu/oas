from pydantic import BaseModel, Field

from tasks.Component.config_base import ConfigBase
from tasks.Component.config_scheduler import Scheduler


class Tower300Settings(BaseModel):
    rounds: int = Field(default=200, ge=0, description='战斗局数，0 为无限。手动进入准备界面后启动。按全局设置处理协作邀请，关闭弹窗后继续爬塔。')


class Tower300(ConfigBase):
    scheduler: Scheduler = Field(default_factory=Scheduler)
    tower_300_settings: Tower300Settings = Field(default_factory=Tower300Settings)
