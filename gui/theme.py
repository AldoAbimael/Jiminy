"""Paletas completas y actualización con propiedades admitidas por cada widget."""
import tkinter

CORNER_RADIUS = 14
BUTTON_HEIGHT = 44
FONT_FAMILY = 'Segoe UI'

PALETTES = {
    'Dark Navy': {
        'BG_MAIN':'#0F172A', 'BG_SIDEBAR':'#101B30', 'SIDEBAR_HOVER':'#253553',
        'BG_HEADER':'#243D6C', 'BG_CARD':'#1E293B', 'BG_CARD_HOVER':'#2D3C52',
        'BG_INNER':'#29384F', 'BG_TABLE':'#29384F', 'BG_OPTION':'#29384F',
        'BORDER_COLOR':'#526581', 'ENTRY_BG':'#16243A',
        'ACCENT_BLUE':'#3B82F6', 'ACCENT_BLUE_HOVER':'#2563EB',
        'ACCENT_PURPLE':'#8B5CF6', 'ACCENT_PURPLE_HOVER':'#7C3AED',
        'ACCENT_CYAN':'#67E8F9', 'ACCENT_AMBER':'#FDE68A',
        'ACCENT_EMERALD':'#6EE7B7', 'ACCENT_EMERALD_HOVER':'#059669',
        'ACCENT_RED':'#FCA5A5', 'ACCENT_RED_HOVER':'#DC2626',
        'TEXT_PRIMARY':'#F8FAFC', 'TEXT_SECONDARY':'#CBD5E1', 'TEXT_MUTED':'#B6C4D8',
        'TEXT_CARD':'#F8FAFC', 'TEXT_CARD_SECONDARY':'#D3DEED',
        'TEXT_INNER':'#F8FAFC', 'TEXT_INNER_SECONDARY':'#D3DEED',
        'HEADER_TEXT':'#FFFFFF', 'NAV_TEXT':'#F1F5F9',
        'BUTTON_TEXT':'#FFFFFF', 'INPUT_TEXT':'#F8FAFC', 'INPUT_PLACEHOLDER':'#B7C7DF',
        'TABLE_SUCCESS':'#A7F3D0', 'TABLE_ERROR':'#FECACA',
    },
    'Tema Morado': {
        'BG_MAIN':'#3d0075', 'BG_SIDEBAR':'#5b0fb0', 'SIDEBAR_HOVER':'#7025c4',
        'BG_HEADER':'#742de1', 'BG_CARD':'#7c3fc1', 'BG_CARD_HOVER':'#8b52cf',
        'BG_INNER':'#9c7fd9', 'BG_TABLE':'#9c7fd9', 'BG_OPTION':'#9c7fd9',
        'BORDER_COLOR':'#b8a0e5', 'ENTRY_BG':'#d2c3ea',
        'ACCENT_BLUE':'#d2c3ea', 'ACCENT_BLUE_HOVER':'#e4d9f4',
        'ACCENT_PURPLE':'#d2c3ea', 'ACCENT_PURPLE_HOVER':'#e4d9f4',
        'ACCENT_CYAN':'#FFFFFF', 'ACCENT_AMBER':'#FFF1B8',
        'ACCENT_EMERALD':'#DCFCE7', 'ACCENT_EMERALD_HOVER':'#166534',
        'ACCENT_RED':'#FFF1F2', 'ACCENT_RED_HOVER':'#991B1B',
        'TEXT_PRIMARY':'#FFFFFF', 'TEXT_SECONDARY':'#F3E8FF', 'TEXT_MUTED':'#E9DBFF',
        'TEXT_CARD':'#FFFFFF', 'TEXT_CARD_SECONDARY':'#FAF5FF',
        'TEXT_INNER':'#211036', 'TEXT_INNER_SECONDARY':'#302044',
        'HEADER_TEXT':'#FFFFFF', 'NAV_TEXT':'#FFFFFF',
        'BUTTON_TEXT':'#241235', 'INPUT_TEXT':'#241235', 'INPUT_PLACEHOLDER':'#59466E',
        'TABLE_SUCCESS':'#07381F', 'TABLE_ERROR':'#610C25',
    },
    'Tema Oscuro Alternativo': {
        'BG_MAIN':'#212a33', 'BG_SIDEBAR':'#3a3d44', 'SIDEBAR_HOVER':'#50545d',
        'BG_HEADER':'#02adb5', 'BG_CARD':'#5ce1e6', 'BG_CARD_HOVER':'#7feaf0',
        'BG_INNER':'#5ce1e6', 'BG_TABLE':'#5ce1e6', 'BG_OPTION':'#efefef',
        'BORDER_COLOR':'#17686f', 'ENTRY_BG':'#efefef',
        'ACCENT_BLUE':'#efefef', 'ACCENT_BLUE_HOVER':'#ffffff',
        'ACCENT_PURPLE':'#efefef', 'ACCENT_PURPLE_HOVER':'#ffffff',
        'ACCENT_CYAN':'#12373B', 'ACCENT_AMBER':'#543800',
        'ACCENT_EMERALD':'#075139', 'ACCENT_EMERALD_HOVER':'#065F46',
        'ACCENT_RED':'#790F28', 'ACCENT_RED_HOVER':'#991B1B',
        'TEXT_PRIMARY':'#F8FAFC', 'TEXT_SECONDARY':'#D7E2ED', 'TEXT_MUTED':'#C0CDDD',
        'TEXT_CARD':'#092C32', 'TEXT_CARD_SECONDARY':'#163D43',
        'TEXT_INNER':'#092C32', 'TEXT_INNER_SECONDARY':'#163D43',
        'HEADER_TEXT':'#062B30', 'NAV_TEXT':'#FFFFFF',
        'BUTTON_TEXT':'#172A33', 'INPUT_TEXT':'#172A33', 'INPUT_PLACEHOLDER':'#4B6069',
        'TABLE_SUCCESS':'#064B2B', 'TABLE_ERROR':'#790F28',
    },
}
for _name, _colors in {
    'Dark Navy': ('#24344b', '#293d56', '#647892'),
    'Tema Morado': ('#9c7fd9', '#ab90e1', '#553187'),
    'Tema Oscuro Alternativo': ('#5ce1e6', '#81e9ed', '#246b72'),
}.items():
    PALETTES[_name].update(zip(('TABLE_ROW_EVEN', 'TABLE_ROW_ODD', 'TABLE_GRID'), _colors))

for _palette in PALETTES.values():
    _palette.update(ACCENT_TEXT_CARD=_palette['ACCENT_CYAN'], ACCENT_TEXT_INNER=_palette['TEXT_INNER'],
                    ACCENT_TEXT_MAIN='#C4D5FF', SUCCESS_MAIN='#A7F3D0', ERROR_MAIN='#FECACA')
    _palette.update(BADGE_VERB='#166534', BADGE_NOUN='#991B1B', BADGE_ADJECTIVE='#5B21B6',
                    BADGE_ADVERB='#075985', BADGE_OTHER='#374151', BADGE_TEXT='#FFFFFF')

ALIASES = {'Púrpura Neón':'Tema Morado', 'Soft Light Mode':'Tema Oscuro Alternativo'}


class Color(str):
    def __new__(cls, value, role=''):
        instance = str.__new__(cls, value)
        instance.role = role
        return instance

    def __reduce__(self):
        return type(self), (str(self), self.role)


CURRENT_THEME = 'Dark Navy'


def select_theme(name):
    global CURRENT_THEME
    name = ALIASES.get(name, name)
    if name not in PALETTES:
        raise ValueError('Tema desconocido.')
    CURRENT_THEME = name
    for role, value in PALETTES[name].items():
        globals()[role] = Color(value, role)


def resolve(value):
    if isinstance(value, (tuple, list)):
        return type(value)(resolve(item) for item in value)
    role = getattr(value, 'role', None)
    return globals()[role] if role in PALETTES[CURRENT_THEME] else value


# Propiedades de configure, no las heredadas que cget puede exponer por accidente.
# CTkSegmentedButton hereda cget de CTkFrame, pero rechaza border_color en configure.
WIDGET_COLORS = {
    'CTk': ('fg_color',), 'CTkToplevel': ('fg_color',),
    'CTkSegmentedButton': ('fg_color','bg_color','selected_color','selected_hover_color',
                          'unselected_color','unselected_hover_color','text_color','text_color_disabled'),
    'CTkScrollableFrame': ('fg_color','bg_color','border_color','scrollbar_fg_color',
                           'scrollbar_button_color','scrollbar_button_hover_color','label_fg_color'),
    'CTkFrame': ('fg_color','bg_color','border_color'),
    'CTkLabel': ('fg_color','bg_color','text_color'),
    'CTkButton': ('fg_color','bg_color','hover_color','border_color','text_color','text_color_disabled',
                  'background_corner_colors'),
    'CTkEntry': ('fg_color','bg_color','border_color','text_color','placeholder_text_color'),
    'CTkOptionMenu': ('fg_color','bg_color','button_color','button_hover_color','text_color',
                      'text_color_disabled','dropdown_fg_color','dropdown_hover_color','dropdown_text_color'),
    'CTkSwitch': ('fg_color','bg_color','progress_color','button_color','button_hover_color','text_color',
                  'text_color_disabled','border_color'),
    'CTkProgressBar': ('fg_color','bg_color','progress_color','border_color'),
    'CTkSlider': ('fg_color','bg_color','progress_color','button_color','button_hover_color','border_color'),
    'CTkScrollbar': ('fg_color','bg_color','button_color','button_hover_color'),
    'CTkTextbox': ('fg_color','bg_color','text_color','border_color'),
    'DropdownMenu': ('fg_color','hover_color','text_color'),
}


def color_properties(widget):
    for cls in type(widget).__mro__:
        if cls.__name__ in WIDGET_COLORS:
            return WIDGET_COLORS[cls.__name__]
    return ()


def install_defaults(ctk):
    defaults = ctk.ThemeManager.theme
    assignments = {
        'CTk': {'fg_color':'BG_MAIN'}, 'CTkToplevel': {'fg_color':'BG_MAIN'},
        'CTkFrame': {'fg_color':'BG_CARD','top_fg_color':'BG_CARD','border_color':'BORDER_COLOR'},
        'CTkLabel': {'text_color':'TEXT_CARD'},
        'CTkButton': {'fg_color':'ACCENT_BLUE','hover_color':'ACCENT_BLUE_HOVER','border_color':'BORDER_COLOR',
                       'text_color':'BUTTON_TEXT','text_color_disabled':'INPUT_PLACEHOLDER'},
        'CTkEntry': {'fg_color':'ENTRY_BG','border_color':'BORDER_COLOR','text_color':'INPUT_TEXT',
                      'placeholder_text_color':'INPUT_PLACEHOLDER'},
        'CTkOptionMenu': {'fg_color':'ENTRY_BG','button_color':'ACCENT_BLUE','button_hover_color':'ACCENT_BLUE_HOVER',
                           'text_color':'INPUT_TEXT','text_color_disabled':'INPUT_PLACEHOLDER'},
        'DropdownMenu': {'fg_color':'BG_INNER','hover_color':'ACCENT_BLUE','text_color':'TEXT_INNER'},
        'CTkSegmentedButton': {'fg_color':'BG_CARD','selected_color':'ACCENT_BLUE','selected_hover_color':'ACCENT_BLUE_HOVER',
                                'unselected_color':'BG_INNER','unselected_hover_color':'BG_INNER',
                                'text_color':'TEXT_INNER','text_color_disabled':'INPUT_PLACEHOLDER'},
        'CTkSwitch': {'fg_color':'BORDER_COLOR','progress_color':'ACCENT_BLUE','button_color':'BUTTON_TEXT',
                       'button_hover_color':'INPUT_PLACEHOLDER','text_color':'TEXT_CARD','text_color_disabled':'INPUT_PLACEHOLDER'},
        'CTkProgressBar': {'fg_color':'BG_INNER','progress_color':'ACCENT_BLUE','border_color':'BORDER_COLOR'},
        'CTkSlider': {'fg_color':'BG_INNER','progress_color':'ACCENT_BLUE','button_color':'ACCENT_BLUE',
                       'button_hover_color':'ACCENT_BLUE_HOVER','border_color':'BORDER_COLOR'},
        'CTkScrollbar': {'fg_color':'BG_MAIN','button_color':'BORDER_COLOR','button_hover_color':'ACCENT_BLUE'},
        'CTkTextbox': {'fg_color':'ENTRY_BG','text_color':'INPUT_TEXT','border_color':'BORDER_COLOR'},
    }
    for kind, mapping in assignments.items():
        for name, role in mapping.items():
            if name in defaults.get(kind, {}):
                defaults[kind][name] = globals()[role]


def apply_to_tree(root, ctk):
    """Actualiza roles de color y canvases internos sin reconstruir la interfaz."""
    ctk.set_appearance_mode('Dark')
    install_defaults(ctk)
    seen = set()
    def visit(widget):
        if id(widget) in seen:
            return
        seen.add(id(widget))
        changes = {}
        for name in color_properties(widget):
            try:
                value = widget.cget(name)
            except (ValueError, AttributeError, tkinter.TclError):
                continue
            replacement = resolve(value)
            if isinstance(value, Color) or (isinstance(value, (list, tuple)) and any(isinstance(c, Color) for c in value)):
                changes[name] = replacement
        if changes:
            widget.configure(**changes)
        for child in widget.winfo_children():
            visit(child)
        if callable(getattr(widget, "apply_theme", None)):
            widget.apply_theme()
    visit(root)


select_theme(CURRENT_THEME)
