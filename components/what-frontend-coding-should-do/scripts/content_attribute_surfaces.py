#!/usr/bin/env python3
"""Which render attribute names carry user-visible copy, and on what surface.

Both render adapters used to emit a content item only for seven attribute names
(`title`, `placeholder`, `alt` and four `aria-*`). Every other copy-bearing prop
of a real design system therefore stayed outside the content map, and on the
React path outside every blocker as well: `<Empty description="暂无数据" />`
produced no item *and* no blocker, because `COMPONENT-CONTENT-ADAPTER-REQUIRED`
only fires when a custom component also carries one of those seven names,
children or a spread. Copy that is neither mapped nor blocked is exactly the
false green this gate exists to remove.

Two layers close it and both are needed:

1. `ATTRIBUTE_SURFACES` registers the names whose surface really is derivable
   from the name — a confirm button's label is button text, an AG Grid
   `headerName` is table heading text. Registered names become ordinary content
   items carrying a real surface. They are deliberately *not* routed through the
   script-content path, which would have to label them `script-config` /
   `SCRIPT-SURFACE-NOT-INFERABLE` and so misreport a surface it could derive.
2. `unregistered_copy_attribute()` is the fail-closed backstop for everything
   else. A custom component's prop set is open-ended, so layer 1 alone would
   leave the *next* unknown name invisible again. Both adapters apply it to
   custom components only, and report such an attribute by name, so a human
   either adjudicates it or the name is registered here. An unregistered
   copy-bearing attribute on a *native* element is knowingly not covered: the
   HTML attribute vocabulary is a closed set, so it belongs in the registry
   below rather than in a runtime blocker nobody can clear.

Two invariants keep the pair honest, and both are machine-checked rather than
asserted here in prose (see `ContentAttributeRegistryTests`):

- every surface registered below is one the adapters already produce from an
  element or from the seven legacy attributes, so registering a name never
  invents a new `surface` value for downstream consumers;
- every name `script_content_extractor.UI_FIELD_NAMES` already treats as
  copy-bearing is either registered below or listed in
  `SURFACE_AMBIGUOUS_ATTRIBUTES`. A name cannot be added to one layer's
  vocabulary and silently forgotten by the other.

`SURFACE_AMBIGUOUS_ATTRIBUTES` is the explicit "route this to layer 2" list: the
name is real copy, but which surface it renders on is not decided by the name, so
guessing would pollute the `surface` field that downstream a11y review reads.
"""

from __future__ import annotations

import re

from script_content_extractor import is_user_visible


UNREGISTERED_ATTRIBUTE_CODE = "UNREGISTERED-CONTENT-ATTRIBUTE"
_NON_ALPHANUMERIC = re.compile(r"[^a-z0-9]+")


def normalize(name: str) -> str:
    """`okText`, `ok-text` and `OK_TEXT` are one name across these frameworks.

    JSX props are camelCase, Vue template attributes are kebab-case and HTML
    attributes are case-insensitive, so a registry keyed on the literal spelling
    would have to list every name three times and would still miss a spelling.
    Collapsing is many-to-one, so every name that matched before this registry
    existed still reaches the same entry.
    """
    return _NON_ALPHANUMERIC.sub("", name.casefold())


ATTRIBUTE_SURFACES: dict[str, str] = {
    # The seven names both adapters recognised before this registry existed.
    # Their surfaces are pinned by a test, so widening cannot silently re-map
    # them.
    "title": "title",
    "placeholder": "placeholder",
    "alt": "alt",
    "arialabel": "aria-label",
    "ariadescription": "aria-description",
    "arialabelledby": "aria-reference",
    "ariadescribedby": "aria-reference",
    # Tooltip text. `surface: title` already means "the HTML title attribute",
    # which is the tooltip, so these do not introduce a new surface.
    "tooltip": "title",
    "headertooltip": "title",
    # Confirm / cancel / action button labels: Ant Design `okText` and
    # `cancelText`, Element Plus `confirm-button-text` and
    # `cancel-button-text`, Vant `button-text` and `action-text`.
    "oktext": "button",
    "canceltext": "button",
    "confirmtext": "button",
    "confirmbuttontext": "button",
    "cancelbuttontext": "button",
    "buttontext": "button",
    "submittext": "button",
    "actiontext": "button",
    # Column headers. Only the names that say "column" get the table-specific
    # surface; `header` alone is a card header as often as a column header, so
    # it gets the general heading surface.
    "headername": "table-heading",
    "columntitle": "table-heading",
    "header": "heading",
    "headertext": "heading",
    "heading": "heading",
    "subtitle": "heading",
    # Field labels: Ant Design `Form.Item`, Element Plus `el-table-column` and
    # `el-form-item`, Vant `Field`.
    "label": "label",
    # In-flow prose. `surface: body` is what the adapters already give text in a
    # `div`/`p`/`span`, which is where all of these render.
    "description": "body",
    "hint": "body",
    "helpertext": "body",
    "help": "body",
    "text": "body",
    "message": "body",
    "summary": "body",
    "emptytext": "body",
    "nodatatext": "body",
    "nomatchtext": "body",
    "notfoundcontent": "body",
    "errormessage": "body",
    "successmessage": "body",
    "warningmessage": "body",
}
# Copy-bearing names whose surface is genuinely not derivable from the name.
# Layer 2 reports them by name instead of guessing:
#   caption  - a table caption in Ant Design's Table, a figure/chart caption
#              elsewhere;
#   content  - the tooltip body, the popover body, or an arbitrary node slot;
#   tip      - a tooltip in one library, visible loading/hint text in another;
#   extra    - an arbitrary node slot next to a title;
#   titles   - a pair of panel labels (Ant Design Transfer), not one string;
#   value    - the form value of a native control, visible copy on some
#              components. Registering it would claim a surface for
#              `<option value="全部">`, whose visible copy is the child text.
SURFACE_AMBIGUOUS_ATTRIBUTES = frozenset({
    "caption", "content", "tip", "extra", "titles", "value",
})


def surface_for(name: str) -> str | None:
    """The content surface this attribute renders on, or None if unregistered."""
    return ATTRIBUTE_SURFACES.get(normalize(name))


def unregistered_copy_attribute(name: str, value: str) -> bool:
    """True when a literal attribute value is copy that no surface covers.

    Layer 2. It reuses the single definition of "is this string user-visible
    copy" instead of a second lookalike, so `class` / `href` / `data-testid` and
    identifier-shaped values stay out while readable non-ASCII stays in.
    """
    return surface_for(name) is None and is_user_visible(value, name)
