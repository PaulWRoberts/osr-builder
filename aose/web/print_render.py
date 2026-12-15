"""The one render path for the standalone print sheet.

``sheet_print.html`` is the only character render in the app with no form and no
link, which is what makes it safe to hand to someone who is not the owner. The
owner's print route, the PDF route, and the public share route all go through
here so that property has a single place to be tested and a single place to be
broken.
"""

from __future__ import annotations

from pathlib import Path

from aose.models.game import GameProfile
from aose.web.templating import make_templates

TEMPLATES_DIR = Path(__file__).parent / "templates"
STATIC_DIR = Path(__file__).parent / "static"

_templates = make_templates(str(TEMPLATES_DIR))

# How an innate ability's uses read: the twin of ``usesPer`` in
# ``frontend/src/lib/uses.js`` ("2/day", "1 per Level", "1 per week", "1 ever").
_PER = {"level": "per Level", "week": "per week", "year": "per year", "ever": "ever"}


def uses_per(ab) -> str:
    """The count and its period of an innate ability row, as the live sheet words it."""
    per = _PER.get(ab.period)
    return f"{ab.max_uses} {per}" if per else f"{ab.max_uses}/day"


_templates.env.filters["uses_per"] = uses_per

# Read once at import so routes don't hit the filesystem per request.
PRINT_CSS = (STATIC_DIR / "print.css").read_text(encoding="utf-8")


def _campaign_context(sheet, projected_spec):
    """Supplement game views with storage labels and explicit instance state."""
    nodes = []
    locations = {}
    instances = {}
    for group in sheet.inventory_groups:
        nodes.append({
            'label': group.label, 'equipment': [*group.equipped, *group.loose],
            'ammo': group.ammo, 'coins': group.coins, 'gems': group.treasure_gems,
            'jewellery': group.treasure_jewellery,
            'magic': [*group.equipped_magic, *group.magic_items, *group.enchanted],
            'sources': group.spell_sources,
            'attacks': group.equipped_attacks if group.kind == 'retainer' else [],
        })
        locations[(group.kind, group.id)] = group.label
        for container in group.containers:
            label = group.label + ' / ' + container.name
            locations[('container', container.instance_id)] = label
            nodes.append({
                'label': label, 'equipment': container.contents,
                'ammo': container.stowed_ammo, 'coins': container.stowed_coins,
                'gems': container.stowed_gems, 'jewellery': container.stowed_jewellery,
                'magic': [*container.stowed_magic, *container.stowed_enchanted],
                'sources': container.stowed_spell_sources, 'attacks': [],
            })
    source_locations = {}
    magic_locations = {}
    if projected_spec is not None:
        for spec in [projected_spec, *(r.spec for r in projected_spec.retainers)]:
            for instance in [*spec.items, *spec.magic_items]:
                instances[instance.instance_id] = {
                    'charges_remaining': instance.charges_remaining,
                    'charges_max': instance.charges_max,
                    'equipped': bool(getattr(instance, 'equip', None) or getattr(instance, 'equipped', False)),
                    'modifiers': instance.extra_modifiers,
                }
                magic_locations[instance.instance_id] = locations.get(
                    (instance.location.kind, instance.location.id), instance.location.kind.title())
            for source in spec.spell_sources:
                source_locations[source.instance_id] = locations.get(
                    (source.location.kind, source.location.id), source.location.kind.title())
    documents = {}
    magic = {}
    for node in nodes:
        for source in node['sources']:
            documents[source.instance_id] = {'source': source, 'location': node['label']}
        for item in node['magic']:
            key = item.instance_id or (item.catalog_id, node['label'])
            magic[key] = {'item': item, 'location': node['label']}
    # These complete views also cover imported instances whose carrier is absent.
    for source in sheet.spell_sources:
        documents.setdefault(source.instance_id, {
            'source': source, 'location': source_locations.get(source.instance_id, 'Carried')})
    for item in sheet.magic_items:
        if item.instance_id:
            magic.setdefault(item.instance_id, {
                'item': item, 'location': magic_locations.get(item.instance_id, 'Carried')})
    return {'campaign_inventory': nodes, 'campaign_documents': list(documents.values()),
            'campaign_magic': list(magic.values()), 'campaign_instances': instances}


def render_print_sheet(sheet, *, game: GameProfile, auto_print: bool, shared_view: bool = False,
                       campaign_view: bool = False, projected_spec=None,
                       identity: dict | None = None) -> str:
    """Render a character sheet as standalone print HTML.

    Args:
        sheet: the assembled ``CharacterSheet`` from ``build_sheet``.
        game: the sheet's own game profile (``data.game``): its terms and
            save letters label the page. Required, so a caller can't forget it.
        auto_print: emit ``onload="window.print()"``. True for the owner's print
            route; False everywhere else — a share link must not ambush its
            viewer with a print dialog.
        shared_view: show the read-only banner.
        campaign_view: include the complete read-only game state, omit notes.
        projected_spec: sanitized campaign CharacterSpec for exact storage labels
            and individual equipment charges; never an owner storage handle.
    """
    return _templates.get_template("sheet_print.html").render(
        sheet=sheet,
        game=game,
        print_css=PRINT_CSS,
        auto_print=auto_print,
        shared_view=shared_view,
        campaign_view=campaign_view,
        identity=identity,
        **(_campaign_context(sheet, projected_spec) if campaign_view else {}),
    )
