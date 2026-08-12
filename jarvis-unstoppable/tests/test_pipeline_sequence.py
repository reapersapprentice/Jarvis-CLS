"""Tests for pipeline sequence recording integration (Phase 4)."""
from dataclasses import dataclass
from unittest.mock import MagicMock, patch


@dataclass
class FakeToolCall:
    name: str
    args: dict


@dataclass
class FakeMemUpdate:
    key: str
    value: str
    kind: str


@dataclass
class FakePlan:
    spoken_response: str = "Done."
    should_speak: bool = True
    tool_calls: list = None
    memory_updates: list = None

    def __post_init__(self):
        self.tool_calls = self.tool_calls or []
        self.memory_updates = self.memory_updates or []


class TestPipelineSequenceRecording:
    """Verify that pipeline records tool sequences for learned anticipation."""

    @patch("app.pipeline.get_llm_adapter")
    @patch("app.pipeline.route")
    @patch("app.pipeline.dispatch")
    @patch("app.pipeline.add_utterance")
    @patch("app.pipeline.maybe_update_summary")
    @patch("app.pipeline.apply_memory_updates")
    @patch("app.pipeline.on_router_start")
    @patch("app.pipeline.on_router_end")
    @patch("app.pipeline.on_tts_start")
    @patch("app.pipeline.on_tts_end")
    def test_records_tool_sequence(
        self, mock_tts_end, mock_tts_start, mock_re, mock_rs,
        mock_mem, mock_sum, mock_utt, mock_dispatch, mock_route, mock_llm
    ):
        """After dispatching tools, pipeline calls record_tool_sequence and record_time_action."""
        plan = FakePlan(
            spoken_response="Files committed.",
            tool_calls=[
                FakeToolCall(name="git_add", args={}),
                FakeToolCall(name="git_commit", args={"msg": "fix"}),
            ],
        )
        mock_route.return_value = plan
        mock_llm.return_value = MagicMock()

        with patch("app.memory.behavior_tracker.get_tracker") as mock_tracker:
            tracker_instance = MagicMock()
            mock_tracker.return_value = tracker_instance

            from app.pipeline import _process_utterance_sync
            _process_utterance_sync("commit my changes", 0.9, speak_callback=MagicMock())

            tracker_instance.record_tool_sequence.assert_called_once_with(["git_add", "git_commit"])
            tracker_instance.record_time_action.assert_called_once()
            # First arg to record_time_action should be the current hour (int)
            args = tracker_instance.record_time_action.call_args[0]
            assert isinstance(args[0], int)
            assert args[1] == "git_add"

    @patch("app.pipeline.get_llm_adapter")
    @patch("app.pipeline.route")
    @patch("app.pipeline.dispatch")
    @patch("app.pipeline.add_utterance")
    @patch("app.pipeline.maybe_update_summary")
    @patch("app.pipeline.apply_memory_updates")
    @patch("app.pipeline.on_router_start")
    @patch("app.pipeline.on_router_end")
    @patch("app.pipeline.on_tts_start")
    @patch("app.pipeline.on_tts_end")
    def test_no_recording_without_tools(
        self, mock_tts_end, mock_tts_start, mock_re, mock_rs,
        mock_mem, mock_sum, mock_utt, mock_dispatch, mock_route, mock_llm
    ):
        """If no tools are dispatched, no sequence recording happens."""
        plan = FakePlan(spoken_response="Hello Sir.", tool_calls=[])
        mock_route.return_value = plan
        mock_llm.return_value = MagicMock()

        with patch("app.memory.behavior_tracker.get_tracker") as mock_tracker:
            tracker_instance = MagicMock()
            mock_tracker.return_value = tracker_instance

            from app.pipeline import _process_utterance_sync
            _process_utterance_sync("hello", 0.9, speak_callback=MagicMock())

            tracker_instance.record_tool_sequence.assert_not_called()
            tracker_instance.record_time_action.assert_not_called()
