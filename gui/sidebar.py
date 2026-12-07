"""Navegación principal con selección y hover animado."""
import customtkinter as ctk
from core.identity import APP_NAME
from gui import theme
from gui.animations import AnimatedButton
from gui.widgets import font, label

NAV_ITEMS = (
    ('dashboard', 'Inicio / Dashboard'),
    ('vocabulary', 'Vocabulario'),
    ('verbs', 'Verbos'),
    ('grammar', 'Gramática'),
    ('learning', 'Mi aprendizaje'),
    ('settings', 'Configuración'),
)


class Sidebar(ctk.CTkFrame):
    def __init__(self, master, on_navigate, **kwargs):
        super().__init__(master, fg_color=theme.BG_SIDEBAR, corner_radius=0, width=225, **kwargs)
        self.on_navigate = on_navigate
        self.nav_buttons = {}
        self.active_view = None
        self.grid_propagate(False)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        brand = ctk.CTkFrame(self, fg_color='transparent')
        brand.grid(row=0, column=0, sticky='ew', padx=22, pady=(30, 24))
        identity = ctk.CTkFrame(brand, fg_color="transparent")
        identity.pack(anchor="w")
        self.brand_label = ctk.CTkLabel(identity, image=master.brand_image, text="")
        self.brand_label.pack(side="left", padx=(0, 8))
        label(identity, APP_NAME, 23, True).pack(side="left")
        label(brand, 'TU ESPACIO DE INGLÉS', 11).pack(anchor='w', pady=(3, 0))
        navigation = ctk.CTkFrame(self, fg_color='transparent')
        navigation.grid(row=1, column=0, sticky='ew', padx=14)
        navigation.grid_columnconfigure(0, weight=1)
        for row, (view_id, text) in enumerate(NAV_ITEMS):
            item = AnimatedButton(navigation, text=text, anchor='w', height=48,
                corner_radius=14, font=font(13, True), fg_color=theme.BG_SIDEBAR,
                text_color=theme.NAV_TEXT, hover_color=theme.SIDEBAR_HOVER,
                command=lambda target=view_id: self.on_navigate(target))
            item.grid(row=row, column=0, sticky='ew', pady=5)
            self.nav_buttons[view_id] = item
        label(self, 'Aprende a tu ritmo.', 12).grid(row=3, column=0, sticky='w', padx=24, pady=24)

    def set_active_view(self, view_id):
        self.active_view = view_id
        for key, item in self.nav_buttons.items():
            active = key == view_id
            item.configure(fg_color=theme.ACCENT_BLUE if active else theme.BG_SIDEBAR,
                text_color=theme.BUTTON_TEXT if active else theme.NAV_TEXT,
                hover_color=theme.ACCENT_BLUE_HOVER if active else theme.SIDEBAR_HOVER)
