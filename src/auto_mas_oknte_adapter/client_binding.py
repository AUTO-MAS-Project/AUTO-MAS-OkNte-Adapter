"""仅接受 PC 客户端，保留宿主的继承和目标删除行为。"""

from typing import Annotated, Literal
from uuid import UUID

from auto_mas_core import AccountGameBinding, GameBinding, GameEntry
from auto_mas_core.host.config import RefField
from pydantic import Field


class ClientRef(RefField):
    def accepts(self, entry: object) -> bool:
        return isinstance(entry, GameEntry) and entry.info.type == "client"


def client_ref(binding: type[GameBinding] | type[AccountGameBinding]) -> ClientRef:
    original = next(
        item
        for item in binding.model_fields["game_id"].metadata
        if isinstance(item, RefField)
    )
    return ClientRef(
        target=original.target,
        default=original.default,
        allow_values=original.allow_values,
        display_field=original.display_field,
        on_delete=original.on_delete,
        on_delete_callback=original.on_delete_callback,
    )


class ClientBinding(GameBinding):
    game_id: Annotated[UUID | Literal["-"], client_ref(GameBinding)] = Field(
        default="-", description="游戏客户端"
    )


class AccountClientBinding(AccountGameBinding):
    game_id: Annotated[
        UUID | Literal["-", "@parent"], client_ref(AccountGameBinding)
    ] = Field(default="-", description="游戏客户端；@parent 继承托管，- 不订阅")
