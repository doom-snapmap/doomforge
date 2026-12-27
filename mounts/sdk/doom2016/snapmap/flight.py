"""Write the native flight controller and its actor binding in DOOM 2016 units."""

from mounts.sdk.core.decl.decltext import fmt, quote, unquote
from mounts.sdk.doom2016.decls import typeinfo
from mounts.sdk.doom2016.decls.build import block
from mounts.sdk.doom2016.units import metres_to_units


# AICOMPONENT_FLIGHT in DOOM 2016's aiComponentId_t.
SLOT = "ptr[23]"
MODE = "AIMOVEMODE_AIR"
LENGTHS = {
    "offset", "radius", "maxHeightDiff", "flyingZOffset", "verticalSpeedRange", "verticalAcceleration",
    "desiredDistanceToMovementLookahead", "allowableDistanceError", "acceleration", "speed",
    "friction", "arrivalRadius", "avoidanceRadius", "innerAvoidanceRadius", "avoidanceSpeed",
}


def component(source, node_path):
    """Return the 2016 decl and any source fields the native controller cannot represent."""
    unsupported = {}

    def convert(src, dest, struct, path):
        fields = typeinfo.fields_of(struct)
        for field in src.children:
            key = field.key
            dotted = ".".join((*path, key))
            cpp = fields.get(key)
            if not cpp:
                unsupported[dotted] = "no equivalent field in DOOM 2016"
            elif cpp == "idAnimWebPath":
                name = unquote(field.value)
                resolved = node_path(name) if name else None
                if resolved:
                    dest.set(key, quote(resolved))
                elif name:
                    unsupported[dotted] = f"animation node is absent from the actor's converted web: {name}"
            elif cpp.startswith(("idTypesafeTime", "idTypesafeNumber")):
                dest.ensure(key).set("value", field.value)
            elif key in LENGTHS:
                if field.is_block:
                    values = dest.ensure(key)
                    for value in field.children:
                        values.set(value.key, fmt(metres_to_units(float(value.value))))
                else:
                    dest.set(key, fmt(metres_to_units(float(field.value))))
            elif field.is_block and (nested := typeinfo.struct_name(cpp)) and typeinfo.lookup_struct(nested):
                convert(field, dest.ensure(key), nested, (*path, key))
            else:
                dest.children.append(field.copy())

    target = block("edit")
    convert(source, target, "idDeclAIComponent_Flight", ())
    return block("", target), unsupported


def bind(entity, component_name):
    constants = entity.find("edit", "aiConstants")
    constants.ensure("movement").set("defaultMovementMode", quote(MODE))
    constants.ensure("components").ensure("ptr").ensure(SLOT).set("componentDecl", quote(component_name))
