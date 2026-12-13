
from unittest.mock import MagicMock, patch

from llm_obs.tracer import configure, _shutdown_provider


def test_configure_registers_atexit_cleanup() -> None:
    with (
        patch("llm_obs.tracer.atexit.register") as mock_register,
        patch("llm_obs.tracer.OTLPSpanExporter"),
    ):
        configure()

        registered_functions = [
            call.args[0] for call in mock_register.call_args_list
        ]

        assert any(
            function.__name__ == "_shutdown_provider"
            for function in registered_functions
        )


def test_shutdown_provider_flushes_and_shuts_down() -> None:
    provider = MagicMock()

    _shutdown_provider(provider)

    provider.force_flush.assert_called_once()
    provider.shutdown.assert_called_once()
