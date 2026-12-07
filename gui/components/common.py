"""Factorías visuales compartidas con colores semánticos y tipografía uniforme."""
import tkinter
import customtkinter as ctk

from gui import theme
from gui.animations import AnimatedButton
from gui.components.option_menu import WidthMatchedOptionMenu


def font(size=13, bold=False):
    # Una descripción fija evita los callbacks y el finalizador Tcl de una fuente con nombre.
    return (theme.FONT_FAMILY, size, 'bold' if bold else 'normal')


def current_color(color, default='TEXT_PRIMARY'):
    return getattr(theme, default) if color is None else theme.resolve(color)


def surface_role(parent):
    while parent is not None:
        try:
            color = parent.cget('fg_color')
            if color != 'transparent':
                return getattr(color,'role','BG_CARD')
        except (AttributeError, ValueError, tkinter.TclError):
            pass
        parent = getattr(parent,'master',None)
    return 'BG_MAIN'


def text_color(parent, color=None):
    role = getattr(color,'role','TEXT_PRIMARY' if color is None else '')
    surface = surface_role(parent)
    inner = surface in ('BG_INNER','BG_TABLE','BG_OPTION','ENTRY_BG','TABLE_ROW_EVEN','TABLE_ROW_ODD')
    main = surface in ('BG_MAIN','BG_SIDEBAR','SIDEBAR_HOVER')
    if role in ('TEXT_PRIMARY','TEXT_SECONDARY','TEXT_MUTED'):
        secondary = role != 'TEXT_PRIMARY'
        if surface == 'BG_HEADER': return theme.HEADER_TEXT
        if surface in ('BG_SIDEBAR','SIDEBAR_HOVER'): return theme.NAV_TEXT
        if surface == 'ENTRY_BG': return theme.INPUT_PLACEHOLDER if secondary else theme.INPUT_TEXT
        if inner: return theme.TEXT_INNER_SECONDARY if secondary else theme.TEXT_INNER
        if main: return theme.TEXT_SECONDARY if secondary else theme.TEXT_PRIMARY
        return theme.TEXT_CARD_SECONDARY if secondary else theme.TEXT_CARD
    if role in ('ACCENT_BLUE','ACCENT_PURPLE','ACCENT_CYAN','ACCENT_AMBER'):
        return theme.ACCENT_TEXT_INNER if inner else theme.ACCENT_TEXT_MAIN if main else theme.ACCENT_TEXT_CARD
    if role in ('ACCENT_EMERALD','ACCENT_RED'):
        success = role == 'ACCENT_EMERALD'
        if inner: return theme.TABLE_SUCCESS if success else theme.TABLE_ERROR
        if main: return theme.SUCCESS_MAIN if success else theme.ERROR_MAIN
    return current_color(color)


class ContextLabel(ctk.CTkLabel):
    def configure(self, **kwargs):
        if 'text_color' in kwargs:
            kwargs['text_color'] = text_color(self.master, kwargs['text_color'])
        return super().configure(**kwargs)


def label(parent, text, size=13, bold=False, color=None, **kwargs):
    kwargs.setdefault('anchor','w')
    kwargs.setdefault('justify','left')
    return ContextLabel(parent, text=text, font=font(size,bold), text_color=text_color(parent,color), **kwargs)


def card(parent, inner=False, **kwargs):
    kwargs.setdefault('fg_color', theme.BG_INNER if inner else theme.BG_CARD)
    kwargs.setdefault('border_color',theme.BORDER_COLOR)
    kwargs.setdefault('border_width',1)
    kwargs.setdefault('corner_radius',theme.CORNER_RADIUS)
    return ctk.CTkFrame(parent, **kwargs)


def button(parent, text, command, color=None, **kwargs):
    color = current_color(color, 'ACCENT_BLUE')
    role = getattr(color,'role','')
    is_surface = role in ('BG_MAIN','BG_CARD','BG_INNER','BG_TABLE','BG_OPTION','BG_HEADER','BORDER_COLOR')
    kwargs.setdefault('height',44)
    if role in ('BG_INNER','BG_TABLE','BG_OPTION'):
        foreground = theme.TEXT_INNER
    elif role == 'BG_HEADER':
        foreground = theme.HEADER_TEXT
    elif role == 'BG_MAIN':
        foreground = theme.TEXT_PRIMARY
    elif is_surface:
        foreground = theme.TEXT_CARD
    else:
        foreground = theme.BUTTON_TEXT
    kwargs.setdefault('text_color',foreground)
    kwargs.setdefault('text_color_disabled',foreground)
    kwargs.setdefault('hover_color', theme.SIDEBAR_HOVER if role == 'BG_MAIN' else
                      theme.BG_CARD_HOVER if is_surface and role not in ('BG_INNER','BG_TABLE','BG_OPTION') else theme.ACCENT_BLUE_HOVER)
    kwargs.setdefault('font',font(13,True))
    return AnimatedButton(parent,text=text,command=command,fg_color=color,
                          corner_radius=theme.CORNER_RADIUS,**kwargs)


def menu(parent, values, command=None):
    return WidthMatchedOptionMenu(parent, values=values, command=command, fg_color=theme.ENTRY_BG,
                           button_color=theme.ACCENT_BLUE, button_hover_color=theme.ACCENT_BLUE_HOVER,
                           dropdown_fg_color=theme.BG_INNER, dropdown_hover_color=theme.ACCENT_BLUE,
                           dropdown_text_color=theme.TEXT_INNER, text_color=theme.INPUT_TEXT,
                           font=font(),height=42,corner_radius=theme.CORNER_RADIUS,dynamic_resizing=False)


def page_header(parent, title, subtitle=''):
    frame=ctk.CTkFrame(parent,fg_color=theme.BG_HEADER,corner_radius=theme.CORNER_RADIUS)
    label(frame,title,24,True,theme.HEADER_TEXT,wraplength=760).pack(fill='x',padx=20,pady=(16,4 if subtitle else 16))
    if subtitle:
        label(frame,subtitle,13,color=theme.HEADER_TEXT,wraplength=760).pack(fill='x',padx=20,pady=(0,16))
    return frame


