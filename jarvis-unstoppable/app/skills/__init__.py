"""Skill registry and builtin skills."""
import logging

from app.skills.builtin.app_control_safe import AppControlSafeSkill
from app.skills.builtin.background_task import BackgroundTaskSkill
from app.skills.builtin.briefing import BriefingSkill
from app.skills.builtin.browser_automate import BrowserAutomateSkill
from app.skills.builtin.browser_context import BrowserContextSkill
from app.skills.builtin.calendar_ics import CalendarIcsSkill
from app.skills.builtin.calendar_write import CalendarWriteSkill
from app.skills.builtin.clipboard import ClipboardReadSkill
from app.skills.builtin.comms_draft import CommsDraftSkill
from app.skills.builtin.device_scan import DeviceScanSkill
from app.skills.builtin.email_draft import EmailDraftSkill
from app.skills.builtin.email_send import EmailSendSkill
from app.skills.builtin.expert_consult import ExpertConsultSkill
from app.skills.builtin.export_conversation import ExportConversationSkill
from app.skills.builtin.files_readonly import FilesReadonlySkill
from app.skills.builtin.holographic_display import HolographicDisplaySkill
from app.skills.builtin.home_automation import HomeAutomationSkill
from app.skills.builtin.inbox_reader import InboxReaderSkill
from app.skills.builtin.knowledge_search import KnowledgeSearchSkill
from app.skills.builtin.llm_stats import LLMStatsSkill
from app.skills.builtin.math_eval_safe import MathEvalSafeSkill
from app.skills.builtin.network_status import NetworkStatusSkill
from app.skills.builtin.news_headlines import NewsHeadlinesSkill
from app.skills.builtin.notes import NotesReadSkill, NotesWriteSkill
from app.skills.builtin.process_control_safe import ProcessControlSafeSkill
from app.skills.builtin.protocol_run import ProtocolRunSkill
from app.skills.builtin.reminders import RemindersSkill
from app.skills.builtin.research_mode import ResearchModeSkill

# --- JARVIS platform skills ---
from app.skills.builtin.screen_capture import ScreenCaptureSkill
from app.skills.builtin.set_volume import SetVolumeSkill
from app.skills.builtin.settings import SettingsSkill
from app.skills.builtin.situational_awareness import SituationalAwarenessSkill
from app.skills.builtin.summarize import SummarizeSkill
from app.skills.builtin.system_status import SystemStatusSkill

# --- Original skills ---
from app.skills.builtin.time_date import TimeDateSkill
from app.skills.builtin.timers import TimersSkill
from app.skills.builtin.translate import TranslateSkill
from app.skills.builtin.unit_convert import UnitConvertSkill
from app.skills.builtin.voice_select import VoiceSelectSkill

# --- Movie-JARVIS level skills ---
from app.skills.builtin.weather import WeatherSkill
from app.skills.builtin.web_readonly import WebReadonlySkill
from app.skills.builtin.wireless_connect import WirelessConnectSkill
from app.skills.registry import dispatch, get_tool_specs, register

__all__ = ["dispatch", "get_tool_specs", "register", "register_all"]

logger = logging.getLogger(__name__)


def register_all() -> None:
    # --- Core skills ---
    register(TimeDateSkill())
    register(SystemStatusSkill())
    register(NetworkStatusSkill())
    register(NotesReadSkill())
    register(NotesWriteSkill())
    register(FilesReadonlySkill())
    register(ClipboardReadSkill())
    register(MathEvalSafeSkill())
    register(UnitConvertSkill())
    register(SummarizeSkill())
    register(TranslateSkill())
    register(KnowledgeSearchSkill())
    register(BrowserContextSkill())
    register(BrowserAutomateSkill())
    register(WebReadonlySkill())
    register(TimersSkill())
    register(RemindersSkill())
    register(CalendarIcsSkill())
    register(SettingsSkill())
    register(AppControlSafeSkill())
    register(ProcessControlSafeSkill())
    register(ResearchModeSkill())
    register(ExportConversationSkill())
    register(SetVolumeSkill())
    register(VoiceSelectSkill())
    register(LLMStatsSkill())

    # --- JARVIS platform skills ---
    register(ScreenCaptureSkill())
    register(EmailDraftSkill())
    register(EmailSendSkill())
    register(CalendarWriteSkill())
    register(CommsDraftSkill())
    register(BriefingSkill())
    register(BackgroundTaskSkill())
    register(ProtocolRunSkill())
    register(ExpertConsultSkill())
    register(DeviceScanSkill())
    register(WirelessConnectSkill())

    # --- Movie-JARVIS level capabilities ---
    register(WeatherSkill())
    register(NewsHeadlinesSkill())
    register(InboxReaderSkill())
    register(SituationalAwarenessSkill())
    register(HomeAutomationSkill())
    register(HolographicDisplaySkill())
    from app.skills.registry import _skills
    logger.info("All skills registered (%d total: core + platform + movie-JARVIS)", len(_skills))
