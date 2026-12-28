# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""
Anka CLI Configuration Data Models & YAML Parser
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Union

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from anka.cli.language import t
from anka.execution.netproxy import parse_hosts


class ConfigError(RuntimeError):
    """A settings file that cannot be used."""


class BudgetConfig(BaseModel):
    """Default budget allocations for sessions and tasks."""

    max_usd_per_task: float = Field(default=5.0, ge=0)
    # Reviews of new pull requests by `/when reviews`: how many a day, each within the task budget.
    pr_reviews_per_day: int = Field(default=3, ge=0, le=50)


class ValidationConfig(BaseModel):
    """How generated changes are checked before they reach the workspace."""

    commands: List[str] = Field(default_factory=list)
    timeout_seconds: float = Field(default=300.0, gt=0)
    max_repairs: int = Field(default=2, ge=0, le=10)
    # Let the model compare each finished change with the request once more.
    second_look: bool = False
    # Run the same calls on the old and the new code and tell the model where they differ.
    behaviour: bool = True
    # Examples written from the request run on the old and the new code; off until a measurement
    # with a real model shows that they help. Read from the user's file only.
    examples: bool = False


class EndpointConfig(BaseModel):
    """A server that speaks the OpenAI chat protocol."""

    url: str = Field(pattern=r"^https?://")
    # The variable that holds the key, so that no key ends up in this file.
    api_key_env: str = ""
    # Sent with every request, for gateways that want their own header (Azure's api-key, say).
    # ${NAME} stands for a variable of the environment, so a secret need not be written here.
    headers: Dict[str, str] = Field(default_factory=dict, repr=False)
    # Added to the address, such as Azure's api-version. ${NAME} works here too.
    query: Dict[str, str] = Field(default_factory=dict)
    # Empty: ask the server.
    models: List[str] = Field(default_factory=list)
    context_window: int = Field(default=32_000, ge=2_000)
    input_usd_per_million: float = Field(default=0.0, ge=0)
    output_usd_per_million: float = Field(default=0.0, ge=0)


class ModelRolesConfig(BaseModel):
    """Models for particular jobs; empty uses the current model. Only from the user's own file."""

    model_config = ConfigDict(extra="forbid")

    # Requests in plan mode.
    plan: str = ""
    # Sub-agents, research and specialists that have no model of their own. Several names, comma
    # separated or as a list, are handed out in turn to the parts of /parts (see anka.agent.lead).
    subagents: str = ""
    # /review and `anka review`.
    review: str = ""
    # Summaries of a long conversation, by /compact or when it has to make room.
    summary: str = ""
    # The main agent's turns that may change files (not plan, review or research).
    write: str = ""
    # The model that answers small approval questions, when agents.model_approves is on.
    approve: str = ""
    # A cheaper model for easy requests in /model auto, when agents.easy_first is on.
    easy: str = ""
    # A stronger model the agent may ask for one hard decision at a time; empty turns this off.
    stronger: str = ""

    @field_validator("subagents", mode="before")
    @classmethod
    def _names_as_text(cls, value: Any) -> Any:
        """A list of names is kept as the comma-separated text the rest of the settings uses."""
        if isinstance(value, list):
            return ", ".join(str(name).strip() for name in value if str(name).strip())
        return value


class McpToolsConfig(BaseModel):
    """Which tools of a server Anka offers; names as the server gives them."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    only: List[str] = Field(default_factory=list)
    # Named "except" in the file; a word of Python, so the field has another name here.
    without: List[str] = Field(default_factory=list, alias="except")


class McpServerConfig(BaseModel):
    """Tools over the Model Context Protocol: a program to start, or an address."""

    command: str = ""
    url: str = Field(default="", pattern=r"^(https?://.+)?$")
    # Plain http is allowed for this server only when the user said yes: a private address on the
    # user's own network (anka/agent/mcp_oauth.py: private_host), set by the question of /mcp add.
    plain_home: bool = False
    # Sent to the address; ${NAME} works as in env.
    headers: Dict[str, str] = Field(default_factory=dict)
    # For `anka mcp login`, where the sign-in service does not register Anka by itself.
    client_id: str = ""
    # Sign-in settings for a server whose own notes are missing or wrong. The issuer must be
    # one the server names; with both issuer and resource set, the server's notes are not read.
    issuer: str = Field(default="", pattern=r"^(https?://\S+)?$")
    resource: str = Field(default="", pattern=r"^(https?://\S+)?$")
    # Where the browser comes back to: a fixed port for a service that allows only one. 0 = any.
    redirect_port: int = Field(default=0, ge=0, le=65535)
    # ${NAME} works here too.
    client_secret: str = Field(default="", repr=False)
    args: List[str] = Field(default_factory=list)
    # ${NAME} stands for a variable of the user's environment.
    env: Dict[str, str] = Field(default_factory=dict)
    enabled: bool = True
    tools: McpToolsConfig = Field(default_factory=McpToolsConfig)
    # "read-only": tools that say they only read run without asking in the console.
    approve: Literal["ask", "read-only"] = "ask"
    # Tools that change nothing, by the user's word, where the server does not say so itself.
    reads: List[str] = Field(default_factory=list)
    # Seconds to wait for the server to start, and for each answer to a tool call.
    start_seconds: float = Field(default=60.0, gt=0, le=3600)
    call_seconds: float = Field(default=300.0, gt=0, le=7200)
    # The folder of a project or plugin whose file proposed this server; set by Anka, never saved.
    origin: str = Field(default="", exclude=True)

    @model_validator(mode="after")
    def _one_way(self) -> "McpServerConfig":
        if bool(self.command) == bool(self.url):
            raise ValueError(t("needs either command or url"))
        # Ports below 1024 need rights of the administrator; a fixed port must be a real one.
        if 0 < self.redirect_port < 1024:
            raise ValueError(t("redirect_port must be 0 or 1024 to 65535"))
        return self


class SearchConfig(BaseModel):
    """Where web searches go. "auto" takes what is set up, else Stack Overflow."""

    engine: Literal["auto", "brave", "tavily", "searxng", "stackoverflow"] = "auto"
    # The address of a SearXNG server.
    url: str = Field(default="", pattern=r"^(https?://.+)?$")


class SandboxConfig(BaseModel):
    """Hosts that a command with access "net" may reach; see ``anka.execution.netproxy``."""

    model_config = ConfigDict(extra="forbid")

    # Names such as pypi.org, or *.npmjs.org for every name below it. Port 443 only.
    allowed_hosts: List[str] = Field(default_factory=list)
    # Whether unattended runs may use those hosts. Nobody is there to see what they reach.
    unattended: bool = False

    @field_validator("allowed_hosts", mode="after")
    @classmethod
    def _names(cls, value: List[str]) -> List[str]:
        try:
            return parse_hosts(value)
        except ValueError as exc:
            raise ValueError(str(exc)) from exc


class HooksConfig(BaseModel):
    """The user's own commands around the work; see ``anka.agent.hooks``."""

    model_config = ConfigDict(extra="forbid")

    # Names of tools, such as "run_command" or "mcp_*", and the command to run.
    before_tool: Dict[str, str] = Field(default_factory=dict)
    after_tool: Dict[str, str] = Field(default_factory=dict)
    done: List[str] = Field(default_factory=list)
    # Commands for the first request of a conversation, for each request, for the
    # moments in which Anka waits for the user, and for each summary.
    session_start: List[str] = Field(default_factory=list)
    prompt: List[str] = Field(default_factory=list)
    needs_input: List[str] = Field(default_factory=list)
    compact: List[str] = Field(default_factory=list)
    # Asked about each question of the user; a hook may allow only what the user need not answer.
    permission: List[str] = Field(default_factory=list)
    # When the console closes, and when a helper starts or ends a task, and when a file changed.
    session_end: List[str] = Field(default_factory=list)
    helper_start: List[str] = Field(default_factory=list)
    helper_end: List[str] = Field(default_factory=list)
    file_changed: List[str] = Field(default_factory=list)
    # Hooks switched off with /hooks off, each named as anka.agent.hooks.hook_id names it.
    disabled: List[str] = Field(default_factory=list)


class GitConfig(BaseModel):
    """What Anka does with Git after a request in the console."""

    # Commit exactly the files a request changed, once its tests passed. Off by default.
    auto_commit: bool = False


class PackagesConfig(BaseModel):
    """Whether new packages are checked against osv.dev; see ``anka.agent.packages``."""

    # "names" looks at names only, offline. "online" also sends name and version to osv.dev.
    check: Literal["names", "online"] = "names"


class PrivacyConfig(BaseModel):
    """Which hosted models may be chosen, by what their providers do with the data sent."""

    # "no_data_kept" offers only the providers you stated keep nothing; see anka.gateway.retention.
    hosted: Literal["any", "no_data_kept"] = "any"
    # Per provider, as the provider's own terms say: "keeps" or "does_not_keep".
    providers: Dict[str, Literal["keeps", "does_not_keep"]] = Field(default_factory=dict)


class KnowledgeBaseConfig(BaseModel):
    """Which tool server and tool search a paid knowledge base; the price is what you write down."""

    server: str
    tool: str = "search"
    price: str = ""


class SharingConfig(BaseModel):
    """Where a shared conversation goes; see anka.conversation.share. Global file only."""

    # "gist" needs the GitHub command gh; "server" puts the file on an address of yours.
    target: Literal["gist", "server"] = "gist"
    # Only for target "server": https, or http on this computer.
    server: str = ""


class UnattendedConfig(BaseModel):
    """How hard Anka tries when nobody watches."""

    # A new attempt starts from scratch when the tests still fail.
    attempts: int = Field(default=1, ge=1, le=5)
    # The model for all attempts after the first.
    retry_model: str = ""
    # Queued tasks to work on at the same time.
    parallel: int = Field(default=1, ge=1, le=8)
    # MCP servers that unattended runs may use; their read-only tools run without a question.
    mcp_servers: List[str] = Field(default_factory=list)
    # Keep the steps of each unattended task in the Anka folder; see anka.execution.trajectory.
    trajectories: bool = False
    # Hours a task waits when every free model rests; 0 means it does not wait at all.
    wait_for_free_hours: float = Field(default=12.0, ge=0, le=168)
    # What an unattended task does when an action needs the user: "refuse" it and go on
    # without it, or "park" the task until the user answers (anka queue answer).
    ask: str = Field(default="refuse", pattern="^(refuse|park)$")


class AgentsConfig(BaseModel):
    """How many sub-agents run at the same time. A project may lower it, never raise it."""

    # Four as before; a local model runs one at a time whatever this says. Six is the most a
    # request may start.
    at_once: int = Field(default=4, ge=1, le=6)
    # Team mode (/team): rounds, questions per member, minutes, and the money of one run in USD
    # (the budget of a task is the most; a team never spends more than that).
    crew_rounds: int = Field(default=3, ge=1, le=4)
    crew_questions: int = Field(default=2, ge=0, le=5)
    crew_minutes: int = Field(default=10, ge=1, le=60)
    crew_budget: float = Field(default=2.0, gt=0, le=50)
    # /parts: questions a part may ask its lead, and how often a lead sends a part back.
    lead_questions: int = Field(default=2, ge=0, le=4)
    lead_reworks: int = Field(default=2, ge=0, le=3)
    # A model may answer the plain questions of a run, allowing each once (see anka.agent.approver).
    # Off unless the user turns it on; a project may only turn it off.
    model_approves: bool = False
    # /model auto starts easy requests on models.easy and moves to models.stronger after a failed
    # check. Off unless the user turns it on and names both models; a project cannot turn it on.
    easy_first: bool = False
    # Background sessions of an open console that run at the same time: one by default, never more
    # than at_once.
    sessions_at_once: int = Field(default=1, ge=1, le=6)


class PermissionsConfig(BaseModel):
    """What must never happen, what is always asked about, and what needs no question.

    See ``anka.agent.policy`` for how a rule is written.
    """

    model_config = ConfigDict(extra="forbid")

    deny: List[str] = Field(default_factory=list)
    ask: List[str] = Field(default_factory=list)
    allow: List[str] = Field(default_factory=list)


class ProjectPermissionsConfig(BaseModel):
    """The rules of a project: it can forbid and make Anka ask, but allow nothing."""

    deny: List[str] = Field(default_factory=list)
    ask: List[str] = Field(default_factory=list)
    # The allow rules it brought along, kept only to tell the user about them.
    ignored: List[str] = Field(default_factory=list)


class InstructionsConfig(BaseModel):
    """Which files of a project the model is told to follow."""

    model_config = ConfigDict(extra="forbid")

    # The rule files of other coding tools, such as .cursor/rules or GEMINI.md.
    others: bool = True


class LspServerConfig(BaseModel):
    """A language server the user adds, or the command of a known one; see anka.agent.lsp."""

    model_config = ConfigDict(extra="forbid")

    command: str
    extensions: List[str] = Field(default_factory=list)


class CopyConfig(BaseModel):
    """What a fresh copy of the project gets and runs; see ``anka.agent.setup_copy``."""

    model_config = ConfigDict(extra="forbid")

    # Commands run in the copy once it is made, such as "npm ci".
    setup: List[str] = Field(default_factory=list)
    # Git-ignored files to copy in, as glob patterns such as ".env.local" or "config/*.json".
    files: List[str] = Field(default_factory=list)


class ExperimentsConfig(BaseModel):
    """Parts still being tried. Each one is a field with a description and is off until the user
    turns it on with `/config experiments.NAME on`; a new part is added here first."""

    model_config = ConfigDict(extra="forbid")


class VoiceConfig(BaseModel):
    """Voice on this computer; see ``anka.voice``. Global file only: no repository chooses it."""

    model_config = ConfigDict(extra="forbid")

    # Read each answer aloud with the system's voice; off until the user switches it on.
    speak: bool = False
    # Size of the local speech model: tiny is fastest and least exact, large the most exact.
    model: Literal["tiny", "base", "small", "medium", "large"] = "base"
    # The language spoken, such as tr or en; auto lets the speech program find it.
    language: str = "auto"

    @field_validator("language", mode="after")
    @classmethod
    def _language(cls, value: str) -> str:
        if not re.fullmatch(r"auto|[a-z]{2,3}", value.strip()):
            raise ValueError(t("language must be auto or a short code such as tr or en"))
        return value.strip()


class ImagesConfig(BaseModel):
    """Pictures made by a provider or a local server; see ``anka.models.images``. Global file only:
    where a picture is sent is the user's choice, and no repository can change it."""

    model_config = ConfigDict(extra="forbid")

    # "" is off; "openai" sends to OpenAI with the OpenAI key; "local" to a server on this computer.
    provider: Literal["", "openai", "local"] = ""
    # The address of the server; empty means OpenAI's own. A local one must be on this computer.
    base_url: str = ""
    # The model name the provider knows, such as gpt-image-1 or the local server's name for one.
    model: str = ""
    # The price of one picture the user knows, in dollars; 0 means it is not known and is said so.
    price_usd: float = Field(default=0.0, ge=0)
    # Set once the console has asked for the price, so that "I do not know" is not asked again.
    price_asked: bool = False


class AnkaCLIConfig(BaseModel):
    """Root configuration schema for anka.yaml."""

    model_config = ConfigDict(populate_by_name=True)

    budget: BudgetConfig = Field(default_factory=BudgetConfig)
    validation: ValidationConfig = Field(default_factory=ValidationConfig)
    # File patterns such as "*.py", and the command that formats them.
    format: Dict[str, str] = Field(default_factory=dict)
    # Formatters the user said yes to, per project folder; used when the project sets no format.
    format_projects: Dict[str, Dict[str, str]] = Field(default_factory=dict)
    # Project folders where the user said no to the formatter offer: it is not made again.
    format_declined: List[str] = Field(default_factory=list)
    # The same for linters and type checkers.
    # Unset runs the project's own type checkers; {} or false turns checks off.
    lint: Union[Dict[str, str], Literal[False], None] = None
    # Only from the global file; see PERSONAL_SETTINGS.
    endpoints: Dict[str, EndpointConfig] = Field(default_factory=dict)
    # Models that take over, in this order, when the chosen one does not answer.
    fallback_models: List[str] = Field(default_factory=list)
    # Other models for some jobs; see ModelRolesConfig.
    models: ModelRolesConfig = Field(default_factory=ModelRolesConfig)
    mcp_servers: Dict[str, McpServerConfig] = Field(default_factory=dict)
    search: SearchConfig = Field(default_factory=SearchConfig)
    # Hosts that commands with network access may reach; from the global file alone.
    sandbox: SandboxConfig = Field(default_factory=SandboxConfig)
    hooks: HooksConfig = Field(default_factory=HooksConfig)
    # "copy" in the file; named copy_ here because BaseModel already has a copy method.
    copy_: CopyConfig = Field(default_factory=CopyConfig, alias="copy")
    # Write every action to the audit log (anka audit). A company or computer rule can turn it on.
    audit: bool = False
    # Keep the computer awake while Anka works; it lets go on a low battery. Global file only.
    stay_awake: bool = True
    # How Anka asks for attention when it waits for the user or ends a long turn.
    notify: Literal["bell", "desktop", "off"] = "bell"
    # A sound with the desktop notice; where the system has none, the bell rings instead.
    notify_sound: bool = False
    # Hours such as 22:00-08:00 when notices, sounds and news wait; a question never waits.
    quiet_hours: str = ""
    # Loads the chosen local model when Anka starts, so the first answer comes at once; off by default.
    keep_ready: bool = False
    # Closing Anka Desktop while work runs: ask, keep the work going in the background, or stop.
    desktop_close: Literal["ask", "keep", "stop"] = "ask"
    # An icon of Anka Desktop in the menu bar or the tray: what runs, what waits, open, quit, update.
    menu_bar: bool = False
    # The look of Anka Desktop: the computer's own, or dark or light whatever the computer says.
    appearance: Literal["system", "dark", "light"] = "system"
    # How much Anka writes to anka.log: errors, warnings (the default) or info; read at each start.
    log_detail: Literal["errors", "warnings", "info"] = "warnings"
    experiments: ExperimentsConfig = Field(default_factory=ExperimentsConfig)
    # How the input box edits: as usual, or with vim keys (the box then says INSERT or NORMAL).
    editing: Literal["normal", "vim"] = "normal"
    unattended: UnattendedConfig = Field(default_factory=UnattendedConfig)
    packages: PackagesConfig = Field(default_factory=PackagesConfig)
    privacy: PrivacyConfig = Field(default_factory=PrivacyConfig)
    sharing: SharingConfig = Field(default_factory=SharingConfig)
    agents: AgentsConfig = Field(default_factory=AgentsConfig)
    git: GitConfig = Field(default_factory=GitConfig)
    # How hard the model thinks. Empty sends nothing about it, and the model decides.
    effort: Literal["", "low", "medium", "high"] = ""
    # Language servers by name: false switches one off, a command adds or replaces it.
    lsp: Dict[str, Union[LspServerConfig, Literal[False]]] = Field(default_factory=dict)
    # The browser look_at_page uses, as a file path; unset finds Chrome, Chromium or Edge.
    browser: Optional[str] = None

    @field_validator("endpoints", mode="after")
    @classmethod
    def _not_the_free_name(cls, value: Dict[str, EndpointConfig]) -> Dict[str, EndpointConfig]:
        # "free/..." names the free models; a server of that name would take them over.
        if "free" in value:
            raise ValueError(
                t("An endpoint cannot be named free: that name is kept for the free models.")
                + " "
                + t("Choose another name.")
            )
        return value

    @field_validator("quiet_hours", mode="after")
    @classmethod
    def _quiet(cls, value: str) -> str:
        from anka.cli.quiet import parse_quiet

        parse_quiet(value)  # Raises a message that says how the hours look.
        return value.strip()

    @field_validator("notify", mode="before")
    @classmethod
    def _yaml_words(cls, value: Any) -> Any:
        # YAML reads a bare off as "no", and on as "yes".
        return {False: "off", True: "bell"}.get(value, value) if isinstance(value, bool) else value

    # Whether Anka keeps notes about a project between conversations; see ``anka.agent.notes``.
    memory: bool = True
    # The user's own rules, from the global file alone.
    permissions: PermissionsConfig = Field(default_factory=PermissionsConfig)
    # Filled from the "permissions" of the project's file; no file can set it by this name.
    project_permissions: ProjectPermissionsConfig = Field(default_factory=ProjectPermissionsConfig)

    instructions: InstructionsConfig = Field(default_factory=InstructionsConfig)

    # Globs of files the model must never read, search, list or send. A project adds to them.
    private_files: List[str] = Field(default_factory=list)

    # Folders and files that no edit may change, and no command may write to. A project adds.
    never_write: List[str] = Field(default_factory=list)

    @field_validator("private_files", "never_write", mode="after")
    @classmethod
    def _globs(cls, value: List[str]) -> List[str]:
        if any(not isinstance(item, str) or not item.strip() for item in value):
            raise ValueError(t("private_files must be a list of file names or patterns"))
        return value

    # A repository must not choose where code is sent, what is spent, or which programs start. Nor
    # what shows up on the user's desktop, whether notes are kept, or what the model is told to follow.

    # Look once a day whether a newer Anka exists; see ``anka.cli.update``.
    update_check: bool = True
    # Checked where they are used, not here: a bad value is told once and the default stays.
    # Keys of the console as "action: key"; see anka.cli.keys_console.
    keys: Any = None
    # Fields of the line under the box, in order; see anka.cli.status_line. None keeps the default.
    status_line: Any = None
    # off, short, explain, teach, or a file of the user's; see anka.agent.styles.
    style: Any = "off"
    # Conversations not used for this many days are removed at start, after asking once; 0 keeps all.
    # Read from the global file alone; see anka.conversation.retention.
    keep_conversations_days: int = Field(default=0, ge=0)
    # Plain text for screen readers: no colour codes, and the live line does not animate.
    plain_text: bool = False
    # The git difftool /diff tool opens the changes in; empty keeps the coloured diff in the console.
    diff_tool: str = ""
    # After a change to a web page: auto checks the site by itself (opens and presses it; the server
    # asks you once); ask asks first each time; off does not check. Read from your own file only.
    site_check: Literal["auto", "ask", "off"] = "auto"
    # One line that offers /skill new after a request that took several tries, at most once a day.
    suggest_skills: bool = True
    # A command of yours that gets each finished conversation as JSON on standard input, to keep it
    # where you like: words, not a shell line; see anka.conversation.store_script. Global file only.
    conversation_script: List[str] = Field(default_factory=list)
    # The folder that "anka sync" and /sync keep notes and skills in, a folder of yours; see anka.cli.sync.
    sync_folder: str = ""
    # A paid knowledge base the model may search through one of your tool servers; see anka.agent.knowledge.
    knowledge_base: Optional["KnowledgeBaseConfig"] = None

    @field_validator("conversation_script", mode="after")
    @classmethod
    def _script_words(cls, value: List[str]) -> List[str]:
        if value and (len(value) > 32 or any(not item.strip() for item in value)):
            raise ValueError(
                t("conversation_script is a list of words, one command and its arguments.")
            )
        return [item for item in value]

    # Off until the user turns it on; one tip a day in the console, see anka.cli.tips.
    tips: bool = False
    # Speech on this computer: reading answers aloud, and the speech model; see VoiceConfig.
    voice: VoiceConfig = Field(default_factory=VoiceConfig)
    images: ImagesConfig = Field(default_factory=ImagesConfig)
    # One grey line with the next step after an answer; Tab takes it. Off ends the line.
    suggest_next: bool = True
    # Three starts for an empty conversation, from the project's facts; typing hides them.
    starts: bool = True


# A repository must not choose where code is sent, what is spent, which programs start, or
# whether Anka asks for news about itself.
PERSONAL_SETTINGS = (
    "endpoints",
    "log_detail",
    "experiments",
    "fallback_models",
    "models",
    "mcp_servers",
    "keep_ready",
    "search",
    "sandbox",
    "hooks",
    "unattended",
    "privacy",
    "git",
    "effort",
    "format_projects",
    "format_declined",
    "lsp",
    "browser",
    "notify",
    "notify_sound",
    "quiet_hours",
    "keep_ready",
    "desktop_close",
    "menu_bar",
    "appearance",
    "tips",
    "editing",
    "stay_awake",
    "audit",
    "memory",
    "instructions",
    "update_check",
    "keys",
    "status_line",
    "style",
    "keep_conversations_days",
    "conversation_script",
    "sharing",
    "voice",
    "images",
    "diff_tool",
    "site_check",
    "sync_folder",
    "knowledge_base",
)


class ConfigManager:
    """Manages global, workspace, and local configuration loading and resolution."""

    def __init__(self, workspace_path: Optional[Path] = None) -> None:
        self.workspace_path = workspace_path or Path.cwd()
        configured_dir = os.environ.get("ANKA_CONFIG_DIR")
        config_root = Path(configured_dir).expanduser() if configured_dir else Path.home() / ".anka"
        self.global_config_path = config_root / "anka.yaml"
        self.workspace_config_path = self.workspace_path / ".anka.yaml"
        self._config: Optional[AnkaCLIConfig] = None

    def load_config(self) -> AnkaCLIConfig:
        """Load and merge configuration hierarchy (Global -> Workspace -> Env)."""
        if self._config is not None:
            return self._config

        config_dict: Dict[str, Any] = {}

        # 1. Global config
        if self.global_config_path.exists():
            config_dict.update(self._parse_yaml(self.global_config_path))
        config_dict.pop("project_permissions", None)
        personal = dict(config_dict)

        # 2. Workspace config override
        from anka.agent import trust  # Here: the agent itself reads the configuration.

        project_rules: Any = None
        project_private: Any = None
        project_locked: Any = None
        # Not used until the user has said yes to the project's own files (see anka.agent.trust).
        if self.workspace_config_path.exists() and trust.allowed(self.workspace_path):
            for section, value in self._parse_yaml(self.workspace_config_path).items():
                if section == "permissions":
                    # Kept apart: a project adds rules, it never replaces those of the user.
                    project_rules = value
                    continue
                if section == "private_files":
                    project_private = value  # Added to the user's list below, never replacing it.
                    continue
                if section == "never_write":
                    project_locked = value  # Likewise: a project can only add folders to protect.
                    continue
                if section in PERSONAL_SETTINGS or section == "project_permissions":
                    continue
                known = config_dict.get(section)
                if isinstance(known, dict) and isinstance(value, dict):
                    value = {**known, **value}
                config_dict[section] = value

        if project_private is not None:
            if not isinstance(project_private, list):
                raise ConfigError(
                    t("{path}: private_files must be a list", path=self.workspace_config_path)
                )
            config_dict["private_files"] = [
                *(config_dict.get("private_files") or []),
                *project_private,
            ]

        if project_locked is not None:
            if not isinstance(project_locked, list):
                raise ConfigError(
                    t("{path}: never_write must be a list", path=self.workspace_config_path)
                )
            config_dict["never_write"] = [
                *(config_dict.get("never_write") or []),
                *project_locked,
            ]

        try:
            if project_rules is not None:
                theirs = PermissionsConfig.model_validate(project_rules)
                config_dict["project_permissions"] = {
                    "deny": theirs.deny,
                    "ask": theirs.ask,
                    # A repository must not bring its own permissions along.
                    "ignored": theirs.allow,
                }
            config = AnkaCLIConfig.model_validate(config_dict)
            # A project may ask for less, but it is the user who pays.
            own = AnkaCLIConfig.model_validate(personal)
            config.budget.max_usd_per_task = min(
                own.budget.max_usd_per_task, config.budget.max_usd_per_task
            )
            config.budget.pr_reviews_per_day = min(
                own.budget.pr_reviews_per_day, config.budget.pr_reviews_per_day
            )
            # Whether the examples run is the user's choice; a repository cannot switch it off.
            config.validation.examples = own.validation.examples
            # Sub-agents may run side by side only as many as the user allows; a project lowers it.
            config.agents.at_once = min(own.agents.at_once, config.agents.at_once)
            # Team limits: a project may lower them, never raise them.
            config.agents.model_approves = (
                own.agents.model_approves and config.agents.model_approves
            )
            config.agents.easy_first = (
                own.agents.easy_first
            )  # Only the user's own file turns it on.
            # A formatter the user said yes to for this folder, when the folder sets none itself.
            if not config.format:
                key = str(self.workspace_path.resolve())
                config.format = dict(own.format_projects.get(key, {}))
            for name in (
                "crew_rounds",
                "crew_questions",
                "crew_minutes",
                "crew_budget",
                "lead_questions",
                "lead_reworks",
            ):
                setattr(
                    config.agents,
                    name,
                    min(getattr(own.agents, name), getattr(config.agents, name)),
                )
            # Sending names to osv.dev is the user's choice: a project may turn that off, not on.
            if own.packages.check == "names":
                config.packages.check = "names"
            # The computer's and the company's rules narrow last, for every reader of the settings.
            from anka.company import rules as company_rules

            try:
                self._config = company_rules.apply_layers(config)
            except company_rules.RulesError as exc:
                raise ConfigError(f"Work stops: {exc}") from exc
        except ValidationError as exc:
            problems = "; ".join(
                f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
                for error in exc.errors()
            )
            raise ConfigError(
                t("The settings are not valid. {problems}", problems=problems)
            ) from exc
        return self._config

    def _parse_yaml(self, path: Path) -> Dict[str, Any]:
        try:
            with open(path, "r", encoding="utf-8") as f:
                parsed = yaml.safe_load(f) or {}
        except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
            raise ConfigError(f"{path} cannot be read: {' '.join(str(exc).split())}") from exc
        if not isinstance(parsed, dict):
            raise ConfigError(t("{path} must contain settings such as budget:", path=path))
        return parsed
