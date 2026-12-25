"""工具契约：ToolSpec / ToolResult / ToolContext 与 @tool 装饰器。

设计要点（参考 MCP / pluggy / LangChain / OpenAI Agents SDK）：
- schema 与实现同源：一个装饰器同时产出两者，避免两处漂移
- 元数据即策略：超时、截断、权限、依赖、返回语义都写在声明里
- 骨架只认 ToolSpec，不认识任何具体工具
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass(slots=True)
class ToolContext:
    """一次工具调用所处的上下文（由骨架填充）。"""

    group_id: int = 0
    user_id: int = 0
    nick: str = ""
    turn_id: str = ""
    raw_text: str = ""
    is_private: bool = False
    is_admin: bool = False
    is_owner: bool = False
    scene: str = ""  # 场景键；留空时兼容旧调用，由 scenes.for_context 按 is_private 推导
    scene_type: str = ""  # 学习/本机能力用的场景类型：group|c2c|local
    tool_images: list[str] = field(default_factory=list)       # 工具返回的临时图片 data URL
    previewed_stickers: set[str] = field(default_factory=set)  # 本轮已预览的表情 id


@dataclass(slots=True)
class ToolResult:
    """统一返回信封：text 给模型看，其余给指标与排错。"""

    tool: str
    ok: bool
    text: str = ""
    error: str = ""          # 结构化错误类型，不直接外泄
    latency_ms: int = 0
    truncated: bool = False
    timed_out: bool = False

    def for_model(self) -> str:
        return self.text or "（工具没有返回内容）"


@dataclass(slots=True)
class ToolSpec:
    """一个工具的完整声明。"""

    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[[dict[str, Any], ToolContext], str]
    timeout: float = 15.0
    max_chars: int = 6000
    scope: tuple[str, ...] = ("group", "private")
    requires: tuple[str, ...] = ()      # 依赖的能力名，如 "search_key"
    return_direct: bool = False         # 结果可直接作为最终回答
    version: str = "1"
    enabled: bool = True
    feature: str = ""        # 所属外置功能模块（features/ 名）；空=核心工具

    def openai_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


def tool(
    *,
    name: str,
    description: str,
    parameters: dict[str, Any] | None = None,
    timeout: float = 15.0,
    max_chars: int = 6000,
    scope: tuple[str, ...] = ("group", "private"),
    requires: tuple[str, ...] = (),
    return_direct: bool = False,
    version: str = "1",
) -> Callable[[Callable[[dict[str, Any], ToolContext], str]], ToolSpec]:
    """把函数声明成一个工具；返回 ToolSpec 供注册表收集。"""

    def deco(fn: Callable[[dict[str, Any], ToolContext], str]) -> ToolSpec:
        return ToolSpec(
            name=name,
            description=description,
            parameters=parameters or {"type": "object", "properties": {}},
            handler=fn,
            timeout=timeout,
            max_chars=max_chars,
            scope=scope,
            requires=requires,
            return_direct=return_direct,
            version=version,
        )

    return deco
