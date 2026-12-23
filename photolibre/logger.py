"""Registro dell'applicazione: un file a rotazione, la console e il registro Qt.

Ogni riga dice dove è successo, come nel registro di ChartLibre:

    applogger.warning("Analisi fallita per {0}".format(path))
    2026-12-21 10:04:12 | WARNING  | Viewer.adjust | Analisi fallita per …

Le operazioni in background scrivono qui invece che su stdout, così anche
una build impacchettata (senza terminale) lascia una traccia. Un messaggio che
l'utente deve leggere non passa da qui: va mostrato in una finestra.
"""
from __future__ import annotations

import logging
import os
import sys
import traceback
from logging.handlers import RotatingFileHandler
from pathlib import Path
from types import TracebackType
from typing import Any, Final, cast

from PySide6.QtCore import QtMsgType, qInstallMessageHandler

_LOGGER_NAME: Final[str] = "photolibre"
LOG_FILE_NAME: Final[str] = "photolibre.log"
_UNKNOWN_CALLER: Final[str] = "<unknown>"

ExceptionInfo = tuple[type[BaseException], BaseException, TracebackType | None]


class LoggedError(RuntimeError):
    """Sollevata quando il chiamante chiede di fermarsi dopo aver registrato il messaggio."""


def default_log_dir() -> Path:
    """Dove sta il registro: la variabile PHOTOLIBRE_LOG_DIR, poi la cartella di sistema."""
    override = os.environ.get("PHOTOLIBRE_LOG_DIR")
    if override:
        return Path(override)
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Logs" / "PhotoLibre"
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return base / "PhotoLibre" / "logs"
    base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    return base / "photolibre" / "logs"


def _caller_qualname(*, stacklevel: int) -> str:
    """Restituisce ``Classe.metodo`` (o ``funzione``) del codice che ha scritto il messaggio.

    Il modulo `logging` registra il nome della funzione ma non la classe: due
    metodi ``reload`` di widget diversi sarebbero indistinguibili nel registro.
    La classe si ricava dal ``self`` o dal ``cls`` del frame chiamante.
    """
    try:
        frame = sys._getframe(stacklevel)
    except (ValueError, AttributeError):
        return _UNKNOWN_CALLER

    function_name = frame.f_code.co_name
    local_names = frame.f_locals

    owner = local_names.get("self")
    if owner is not None:
        return f"{type(owner).__name__}.{function_name}"

    owner_class = local_names.get("cls")
    if isinstance(owner_class, type):
        return f"{owner_class.__name__}.{function_name}"

    return function_name


class _CallerFilter(logging.Filter):
    """Garantisce che ogni record abbia l'attributo ``caller``.

    I record scritti con `logging.getLogger(...)` da librerie non passano da
    ``_log_with_caller``: senza questo filtro il formatter darebbe KeyError.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "caller"):
            record.caller = f"{record.module}.{record.funcName}"
        return True


class PhotoLibreLogger(logging.Logger):
    """Logger che registra anche il chiamante (``Classe.metodo``).

    Con ``raise_error=True`` solleva ``LoggedError`` *dopo* aver scritto il
    record: il messaggio arriva al file anche se il chiamante si ferma.
    """

    def debug(self, msg: object, *args: object, raise_error: bool = False, **kwargs: Any) -> None:
        self._log_with_caller(logging.DEBUG, msg, args, raise_error, **kwargs)

    def info(self, msg: object, *args: object, raise_error: bool = False, **kwargs: Any) -> None:
        self._log_with_caller(logging.INFO, msg, args, raise_error, **kwargs)

    def warning(self, msg: object, *args: object, raise_error: bool = False, **kwargs: Any) -> None:
        self._log_with_caller(logging.WARNING, msg, args, raise_error, **kwargs)

    def error(self, msg: object, *args: object, raise_error: bool = False, **kwargs: Any) -> None:
        self._log_with_caller(logging.ERROR, msg, args, raise_error, **kwargs)

    def critical(self, msg: object, *args: object, raise_error: bool = False, **kwargs: Any) -> None:
        self._log_with_caller(logging.CRITICAL, msg, args, raise_error, **kwargs)

    def exception(self, msg: object, *args: object,
                  exc_info: bool | BaseException | ExceptionInfo = True,
                  raise_error: bool = False, **kwargs: Any) -> None:
        """Errore con la traccia dell'eccezione in corso: da usare in un ``except``."""
        kwargs["exc_info"] = exc_info
        self._log_with_caller(logging.ERROR, msg, args, raise_error, **kwargs)

    def _log_with_caller(self, level: int, msg: object, args: tuple[object, ...],
                         raise_error: bool, **kwargs: Any) -> None:
        if not self.isEnabledFor(level):
            if raise_error:
                raise LoggedError(str(msg) % args if args else str(msg))
            return
        extra = dict(cast(dict[str, Any], kwargs.pop("extra", {}) or {}))
        extra.setdefault("caller", _caller_qualname(stacklevel=3))
        kwargs["extra"] = extra
        super()._log(level, msg, args, **kwargs)
        if raise_error:
            raise LoggedError(str(msg) % args if args else str(msg))


class AppLogger:
    """Il logger dell'applicazione: configurazione una volta sola e hook globali."""

    _logger: PhotoLibreLogger | None = None
    _hooks_installed: bool = False

    @classmethod
    def configure(cls, log_dir: Path | None = None, *, console_level: int = logging.INFO,
                  file_level: int = logging.WARNING, max_bytes: int = 1_000_000,
                  backup_count: int = 3) -> PhotoLibreLogger:
        """Configura il logger (una volta sola) e lo restituisce."""
        if cls._logger is not None:
            return cls._logger

        logging.setLoggerClass(PhotoLibreLogger)
        logger = cast(PhotoLibreLogger, logging.getLogger(_LOGGER_NAME))
        logger.setLevel(logging.DEBUG)
        logger.propagate = False

        formatter = logging.Formatter(
            fmt="%(asctime)s | %(levelname)-8s | %(caller)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S")
        # Sugli handler, non sul logger: i filtri di un logger non vedono i record che
        # arrivano dai suoi figli (photolibre.i18n e gli altri moduli).
        with_caller = _CallerFilter()

        console = logging.StreamHandler()
        console.setLevel(console_level)
        console.setFormatter(formatter)
        console.addFilter(with_caller)
        logger.addHandler(console)

        directory = log_dir or default_log_dir()
        try:
            directory.mkdir(parents=True, exist_ok=True)
            file_handler = RotatingFileHandler(directory / LOG_FILE_NAME, maxBytes=max_bytes,
                                               backupCount=backup_count, encoding="utf-8")
        except OSError as exc:
            # Senza un file il programma deve comunque partire: resta la console.
            logger.warning("Registro su file non disponibile: %s", exc)
        else:
            file_handler.setLevel(file_level)
            file_handler.setFormatter(formatter)
            file_handler.addFilter(with_caller)
            logger.addHandler(file_handler)

        cls._logger = logger
        logger.debug("Registro: %s", directory)
        return logger

    @classmethod
    def reset(cls) -> None:
        """Stacca gli handler e dimentica la configurazione (per i test, o una nuova cartella)."""
        logger = cls._logger or cast(PhotoLibreLogger, logging.getLogger(_LOGGER_NAME))
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
            handler.close()
        cls._logger = None

    @classmethod
    def get_logger(cls) -> PhotoLibreLogger:
        """Il logger configurato, inizializzandolo se serve."""
        return cls._logger or cls.configure()

    @classmethod
    def install_hooks(cls) -> None:
        """Porta nel registro le eccezioni non gestite e i messaggi interni di Qt."""
        if cls._hooks_installed:
            return
        cls._hooks_installed = True

        def log_uncaught(kind: type[BaseException], value: BaseException,
                         tb: TracebackType | None) -> None:
            cls.get_logger().critical("Eccezione non gestita: %s", "".join(
                traceback.format_exception(kind, value, tb)).rstrip())

        sys.excepthook = log_uncaught
        qInstallMessageHandler(cls._handle_qt_message)

    @classmethod
    def _handle_qt_message(cls, mode: QtMsgType, context: object, message: str) -> None:
        """Gli avvisi di Qt (QSS sconosciuti, layout, pittura) finiscono nel file."""
        del context
        logger = cls.get_logger()
        if mode in (QtMsgType.QtCriticalMsg, QtMsgType.QtFatalMsg):
            logger.critical("Qt: %s", message)
        elif mode == QtMsgType.QtWarningMsg:
            logger.warning("Qt: %s", message)
        else:
            logger.debug("Qt: %s", message)


def get_logger() -> PhotoLibreLogger:
    """Il logger dell'applicazione."""
    return AppLogger.get_logger()


# Il logger si configura appena il modulo viene importato, così ogni import è sicuro.
applogger: PhotoLibreLogger = AppLogger.configure()
