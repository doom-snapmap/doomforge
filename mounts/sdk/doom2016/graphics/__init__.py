"""The Graphics SDK's writer: a converted demon's layered and particle materials as Snapmap+ looks.

A look is a material whose first key is ``look`` (``docs/graphics-sdk.md`` of the product). The writer here knows the
look's fields and nothing else: no render program, no render parm of the platform's programs, no source game.
"""

from mounts.sdk.doom2016.graphics.looks import (  # noqa: F401
    Layer,
    LayeredLook,
    ParticleLook,
    layered_material_lines,
    parse_particle_look,
    particle_material_lines,
)
