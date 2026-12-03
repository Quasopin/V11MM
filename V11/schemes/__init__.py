"""Геометрия схем подстанций."""

from .scheme_1 import get_geometry as scheme_1
from .scheme_3N import get_geometry as scheme_3n
from .scheme_4N import get_geometry as scheme_4n
from .scheme_5AN import get_geometry as scheme_5an
from .scheme_5N import get_geometry as scheme_5n
from .scheme_6 import get_geometry as scheme_6
from .scheme_6N import get_geometry as scheme_6n
from .scheme_7 import get_geometry as scheme_7
from .scheme_8 import get_geometry as scheme_8
from .scheme_9 import get_geometry as scheme_9
from .scheme_9AN import get_geometry as scheme_9an
from .scheme_9N import get_geometry as scheme_9n
from .scheme_12 import get_geometry as scheme_12
from .scheme_12N import get_geometry as scheme_12n
from .scheme_13 import get_geometry as scheme_13
from .scheme_13N import get_geometry as scheme_13n
from .scheme_14 import get_geometry as scheme_14
from .scheme_15 import get_geometry as scheme_15
from .scheme_16 import get_geometry as scheme_16
from .scheme_17 import get_geometry as scheme_17

SCHEME_GEOMETRY_BUILDERS = {
    "1": scheme_1,
    "3Н": scheme_3n,
    "4Н": scheme_4n,
    "5Н": scheme_5n,
    "5АН": scheme_5an,
    "6": scheme_6,
    "6Н": scheme_6n,
    "7": scheme_7,
    "8": scheme_8,
    "9": scheme_9,
    "9Н": scheme_9n,
    "9АН": scheme_9an,
    "12": scheme_12,
    "12Н": scheme_12n,
    "13": scheme_13,
    "13Н": scheme_13n,
    "14": scheme_14,
    "15": scheme_15,
    "16": scheme_16,
    "17": scheme_17,
}

# Своя геометрия упрощённого вида; у остальных схем упрощённый вид получается из развёрнутого.
from .scheme_8 import get_compact_geometry as scheme_8_compact  # noqa: E402
from .scheme_9N import get_compact_geometry as scheme_9n_compact  # noqa: E402

COMPACT_GEOMETRY_BUILDERS = {
    "8": scheme_8_compact,
    "9Н": scheme_9n_compact,
}

from ._common import (
    LOW_SIDE_COLOR,
    TRANSFORMER_LIMITS,
    SchemeError,
    clamp_count,
    clamp_lines,
    line_limits,
    transformer_outputs,
    transformer_symbol,
    verify_geometry,
)  # noqa: E402
