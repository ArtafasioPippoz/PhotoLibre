"""Il repository: una cartella con le foto, ordinate per data, e il suo database.

Si importa da una cartella esterna (i file identici non entrano due volte), tutte le
analisi lavorano sulle copie del repository, e la pulizia toglie foto dal database
lasciando nella tabella `removed` quanto serve per annullare."""

from .common import *  # noqa: F401,F403
from .event_ops import *  # noqa: F401,F403
from .export import *  # noqa: F401,F403
from .library import *  # noqa: F401,F403
from .enhance import *  # noqa: F401,F403
