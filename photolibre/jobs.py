"""I lavori in secondo piano: i thread (Job, FileCheck) e la coda della finestra
(JobQueue), che li fa partire uno alla volta con avanzamento e Stop."""
from __future__ import annotations

import atexit
import os
import time
import weakref
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import QApplication, QProgressDialog

from photolibre import cloud, core, priority, tagging
from photolibre.i18n import _

#: I thread in secondo piano ancora vivi (Job e FileCheck).
_THREADS: weakref.WeakSet = weakref.WeakSet()


@atexit.register
def _stop_threads() -> None:
    """All'uscita di Python ferma e aspetta i thread ancora in corsa. Uno script che
    esce mentre un lavoro gira (la finestra rimanda la chiusura) altrimenti fa
    distruggere a PySide un QThread vivo, e Qt interrompe tutto («QThread: Destroyed
    while thread is still running»). Registrata dopo PySide, gira prima della sua
    pulizia."""
    for thread in list(_THREADS):
        try:
            if not thread.isRunning():
                continue
            thread.cancelled = thread.stopped = True
            thread.wait(30000)
        except RuntimeError:  # l'oggetto C++ è già stato distrutto
            pass


#: Dopo quanto tempo senza lavori né ricerche si liberano i modelli AI.
MODELS_IDLE_MS = 3 * 60 * 1000


class Job(QThread):
    """Un lavoro lungo (analisi AI) che gira fuori dalla finestra.

    Ha un suo collegamento al catalogo, perché SQLite non si usa da due thread insieme.
    `work(catalog, tick)` fa il lavoro; `tick` aggiorna l'avanzamento e ritorna False
    quando si chiede di fermarsi: quanto fatto fin lì resta salvato.
    """
    progress = Signal(int, int, str)

    def __init__(self, db_path: Path, work, parent=None):
        super().__init__(parent)
        self.db_path = db_path
        self.work = work
        self.cancelled = False
        self.result = None
        self.error: Exception | None = None
        self._last = 0.0
        _THREADS.add(self)

    def tick(self, i: int, n: int, name: str) -> bool:
        # Al massimo 20 aggiornamenti al secondo: con file piccoli ne arriverebbero
        # migliaia, e la finestra passerebbe il tempo a ridisegnare la barra.
        now = time.monotonic()
        if now - self._last >= 0.05 or (n and i >= n):
            self._last = now
            self.progress.emit(i, n, name)
        return not self.cancelled

    def run(self) -> None:
        priority.lower()
        catalog = None
        try:
            catalog = core.Catalog(self.db_path)
            self.result = self.work(catalog, self.tick)
        except Exception as exc:  # il messaggio si mostra nella finestra, a lavoro finito
            self.error = exc
        finally:
            if catalog:
                catalog.close()


class FileCheck(QThread):
    """Conta in secondo piano i file solo nel cloud e quelli mancanti o vuoti: con decine
    di migliaia di foto su un disco esterno (magari occupato da una scansione) sono
    altrettante letture del disco, che non devono fermare la finestra."""
    counted = Signal(int, bool, int, int)  # giro, sincronizzata, solo nel cloud, assenti

    def __init__(self, turn: int, root: Path | None, rows: list[dict], parent=None):
        super().__init__(parent)
        self.turn, self.root, self.rows = turn, root, rows
        self.stopped = False
        _THREADS.add(self)

    def run(self) -> None:
        priority.lower()
        synced = self.root is not None and cloud.is_synced(self.root)
        missing = absent = 0
        for row in self.rows:  # una sola lettura per file, per entrambi i conteggi
            if self.stopped:
                return
            try:
                info = os.stat(row["src_path"])
            except OSError:
                absent += 1
                continue
            missing += bool(getattr(info, "st_flags", 0) & cloud.DATALESS)
            if info.st_size <= 0 or (row["size_bytes"] and info.st_size != row["size_bytes"]):
                absent += 1
        self.counted.emit(self.turn, synced, missing, absent)


class JobQueue:
    """La coda dei lavori di MainWindow: uno alla volta, con avanzamento e Stop."""

    def _job_running(self) -> bool:
        """Mentre un'analisi gira, le altre operazioni sul catalogo aspettano."""
        if self._job is None:
            return False
        self.status.setText(_("A job is running: wait for it or press Stop."))
        return True

    def _enqueue(self, name: str, start) -> bool:
        """Se un lavoro è in corso mette `start` in coda e ritorna True."""
        if self._job is None:
            return False
        if name not in [queued for queued, _start in self._queue]:
            self._queue.append((name, start))
            self._show_queue()
        self.status.setText(_("Queued: {0}. It starts by itself, on the new photos only.")
                            .format(name))
        return True

    def _run_next(self) -> None:
        """Avvia il prossimo lavoro in coda; quelli che non hanno nulla da fare si saltano."""
        while self._job is None and self._queue and not self._close_requested:
            _name, start = self._queue.pop(0)
            self._queued = True
            try:
                start()
            finally:
                self._queued = False
        self._show_queue()

    def _empty_queue(self) -> None:
        self._queue.clear()
        self._show_queue()

    def _show_queue(self) -> None:
        self.queue_box.setVisible(bool(self._queue))
        self.queue_label.setText(_("Next: {0}").format(
            "  →  ".join(name for name, _start in self._queue)))

    def _start_job(self, label: str, verb: str, work, finished, describe=None,
                   live: bool = False) -> None:
        """Avvia `work(catalog, tick)` in secondo piano; a fine lavoro chiama
        `finished(risultato, fermato, errore)` nella finestra. `describe(nome)`, se
        c'è, scrive la riga di avanzamento al posto di quella standard. Con `live` (le
        importazioni) le foto nuove compaiono in tabella mentre il lavoro va avanti."""
        if self._job_running() or not self.catalog:
            return
        self._flush_viewer()
        job = Job(self.catalog.db_path, work, self)
        self._job = job
        self.job_label.setText(label)
        self.job_bar.setRange(0, 0)  # finché i modelli si caricano non c'è un totale
        self.job_stop.setEnabled(True)
        self.job_box.setVisible(True)

        def show(i: int, n: int, name: str) -> None:
            self.job_bar.setRange(0, n)
            self.job_bar.setValue(i - 1)
            count = f"{i}/{n}" if n else str(i)  # n = 0: il totale non si sa ancora
            if job.cancelled:
                text = _("Stopping…")
            elif describe:
                text = describe(name)
            else:
                text = f"{verb} {name} ({count})"
            self.job_label.setText(text)

        def done() -> None:
            self._live_timer.stop()
            stopped = job.cancelled
            self._job = None
            self.job_box.setVisible(False)
            job.deleteLater()
            error = job.error
            # Interrotto o fallito: chi veniva dopo contava su questo lavoro.
            dropped = len(self._queue) if stopped or error else 0
            if stopped or error:
                self._empty_queue()
            finished(job.result, stopped, error)
            if dropped:
                self.status.setText(self.status.text()
                                    + _(" Queue emptied: {0} jobs not started.").format(dropped))
            if self._close_requested:
                QTimer.singleShot(0, self.close)
            else:
                self._run_next()
                self._models_timer.start()  # riparte dall'ultimo lavoro finito

        job.progress.connect(show)
        job.finished.connect(done)
        job.start()
        if live:
            self._live_timer.start()

    def _release_models(self) -> None:
        if self._job is None and self._operation is None:
            tagging.release_models()
        else:  # qualcosa li sta usando: si riprova più tardi
            self._models_timer.start()

    def _stop_job(self) -> None:
        """Ferma il lavoro in corso; la coda si svuota quando si è fermato."""
        if self._job is not None:
            self._job.cancelled = True
            self.job_stop.setEnabled(False)
            self.job_label.setText(_("Stopping…"))

    def _progress(self, label: str, total: int, verb: str):
        """(finestra di avanzamento, funzione da chiamare a ogni foto).

        «Interrompi» ferma il lavoro: quanto fatto fin lì resta salvato.
        """
        progress = QProgressDialog(label, _("Stop"), 0, total, self)
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(0)
        self._operation = progress

        def tick(i: int, n: int, name: str) -> bool:
            progress.setMaximum(n)
            progress.setValue(i - 1)
            progress.setLabelText(f"{verb} {name} ({i}/{n})")
            QApplication.processEvents()
            return not progress.wasCanceled()

        return progress, tick

    def _finish(self, progress: QProgressDialog) -> bool:
        """Chiude l'avanzamento. True se il lavoro è stato interrotto."""
        self._models_timer.start()
        stopped = progress.wasCanceled()  # va letto prima: la chiusura "annulla"
        progress.close()
        self._operation = None
        if self._close_requested:  # si era chiesto di uscire: ora che è salvato
            QTimer.singleShot(0, self.close)
        return stopped
