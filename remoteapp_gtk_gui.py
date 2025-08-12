#!/usr/bin/env python3
"""
RemoteApp GTK GUI – Updated for new remoteapp_core API
Includes:
- Updated Install flow (local or remote installer path)
- Add App flow
- Remove App button
- Settings dialog for config editing
- Optional debugpy support
"""

import gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk, GObject, Gdk, GLib
import threading
import os
import sys
import time
from typing import List

# --- Optional debugpy support ---
try:
    import debugpy
    debugpy.listen(("0.0.0.0", 5678))
    print("✅ debugpy listening on port 5678. Attach debugger to continue.")
    debugpy.wait_for_client()
except ImportError:
    pass

# --- Import Core ---
try:
    from remoteapp_core import RemoteAppCore, RemoteApp, AvailableApp, ServerStatus
except ImportError:
    print("Error: remoteapp_core.py not found in this directory.")
    sys.exit(1)

# --- Settings Dialog ---
class SettingsDialog(Gtk.Dialog):
    def __init__(self, parent, core: RemoteAppCore):
        super().__init__(title="Settings", transient_for=parent, flags=0)
        self.core = core
        self.set_default_size(400, 300)
        self.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
                         Gtk.STOCK_OK, Gtk.ResponseType.OK)

        notebook = Gtk.Notebook()
        self.get_content_area().pack_start(notebook, True, True, 0)

        # Server tab
        server_box = Gtk.Grid(column_spacing=10, row_spacing=5, margin=10)
        notebook.append_page(server_box, Gtk.Label(label="Server"))

        self.entry_host = self._add_labeled_entry(server_box, "Host:", 0, self.core.get_config('server', 'host'))
        self.entry_port = self._add_labeled_entry(server_box, "Port:", 1, self.core.get_config('server', 'port'))
        self.entry_token = self._add_labeled_entry(server_box, "API Token:", 2, self.core.get_config('server', 'api_token'))
        self.check_https = Gtk.CheckButton(label="Use HTTPS")
        self.check_https.set_active(self.core.config.getboolean('server', 'use_https', fallback=False))
        server_box.attach(self.check_https, 1, 3, 1, 1)

        # RDP tab
        rdp_box = Gtk.Grid(column_spacing=10, row_spacing=5, margin=10)
        notebook.append_page(rdp_box, Gtk.Label(label="RDP"))
        self.entry_username = self._add_labeled_entry(rdp_box, "Username:", 0, self.core.get_config('rdp', 'username'))
        self.entry_password = self._add_labeled_entry(rdp_box, "Password:", 1, self.core.get_config('rdp', 'password'))
        self.entry_domain = self._add_labeled_entry(rdp_box, "Domain:", 2, self.core.get_config('rdp', 'domain'))
        self.entry_rdp_port = self._add_labeled_entry(rdp_box, "Port:", 3, self.core.get_config('rdp', 'port'))
        self.entry_flags = self._add_labeled_entry(rdp_box, "Additional Flags:", 4, self.core.get_config('rdp', 'additional_flags'))

        # Client tab
        client_box = Gtk.Grid(column_spacing=10, row_spacing=5, margin=10)
        notebook.append_page(client_box, Gtk.Label(label="Client"))
        self.check_auto_refresh = Gtk.CheckButton(label="Auto Refresh")
        self.check_auto_refresh.set_active(self.core.config.getboolean('client', 'auto_refresh', fallback=True))
        client_box.attach(self.check_auto_refresh, 1, 0, 1, 1)
        self.check_cache_apps = Gtk.CheckButton(label="Cache Apps")
        self.check_cache_apps.set_active(self.core.config.getboolean('client', 'cache_apps', fallback=True))
        client_box.attach(self.check_cache_apps, 1, 1, 1, 1)
        self.entry_check_interval = self._add_labeled_entry(client_box, "Check Interval (s):", 2,
            self.core.get_config('client', 'check_interval'))

        self.show_all()

    def _add_labeled_entry(self, container, label_text, row, default_value=""):
        label = Gtk.Label(label=label_text)
        label.set_xalign(0)
        entry = Gtk.Entry()
        entry.set_text(default_value)
        container.attach(label, 0, row, 1, 1)
        container.attach(entry, 1, row, 1, 1)
        return entry

    def save_changes(self):
        self.core.set_config('server', 'host', self.entry_host.get_text())
        self.core.set_config('server', 'port', self.entry_port.get_text())
        self.core.set_config('server', 'api_token', self.entry_token.get_text())
        self.core.set_config('server', 'use_https', str(self.check_https.get_active()))
        self.core.set_config('rdp', 'username', self.entry_username.get_text())
        self.core.set_config('rdp', 'password', self.entry_password.get_text())
        self.core.set_config('rdp', 'domain', self.entry_domain.get_text())
        self.core.set_config('rdp', 'port', self.entry_rdp_port.get_text())
        self.core.set_config('rdp', 'additional_flags', self.entry_flags.get_text())
        self.core.set_config('client', 'auto_refresh', str(self.check_auto_refresh.get_active()))
        self.core.set_config('client', 'cache_apps', str(self.check_cache_apps.get_active()))
        self.core.set_config('client', 'check_interval', self.entry_check_interval.get_text())
        self.core.save_config()

# --- Main GUI ---
class RemoteAppGUI:
    def __init__(self):
        self.core = RemoteAppCore(event_callback=self.on_core_event)
        self.current_apps: List[RemoteApp] = []
        self.search_timeout_id = None
        self.init_ui()
        self.setup_styles()
        self.start_status_monitor()
        self.refresh_apps()

    def init_ui(self):
        self.window = Gtk.Window()
        self.window.set_title("RemoteApp Manager")
        self.window.set_default_size(1000, 700)
        self.window.set_icon_name("applications-utilities")
        self.window.connect("destroy", self.on_quit)

        main_vbox = Gtk.VBox(spacing=0)
        self.window.add(main_vbox)
        self.create_toolbar(main_vbox)
        content_paned = Gtk.HPaned()
        main_vbox.pack_start(content_paned, True, True, 0)
        self.create_sidebar(content_paned)
        self.create_main_area(content_paned)
        self.create_status_bar(main_vbox)
        content_paned.set_position(250)

    def create_toolbar(self, parent):
        toolbar = Gtk.Toolbar()
        toolbar.set_style(Gtk.ToolbarStyle.BOTH)
        parent.pack_start(toolbar, False, False, 0)

        btn_refresh = Gtk.ToolButton.new_from_stock(Gtk.STOCK_REFRESH)
        btn_refresh.set_label("Refresh")
        btn_refresh.connect("clicked", self.on_refresh_clicked)
        toolbar.insert(btn_refresh, -1)

        toolbar.insert(Gtk.SeparatorToolItem(), -1)

        self.launch_btn = Gtk.ToolButton.new_from_stock(Gtk.STOCK_MEDIA_PLAY)
        self.launch_btn.set_label("Launch")
        self.launch_btn.set_sensitive(False)
        self.launch_btn.connect("clicked", self.on_launch_clicked)
        toolbar.insert(self.launch_btn, -1)

        self.launch_file_btn = Gtk.ToolButton.new_from_stock(Gtk.STOCK_OPEN)
        self.launch_file_btn.set_label("Open File")
        self.launch_file_btn.set_sensitive(False)
        self.launch_file_btn.connect("clicked", self.on_launch_with_file_clicked)
        toolbar.insert(self.launch_file_btn, -1)

        toolbar.insert(Gtk.SeparatorToolItem(), -1)

        btn_install = Gtk.ToolButton.new_from_stock(Gtk.STOCK_ADD)
        btn_install.set_label("Install")
        btn_install.connect("clicked", self.on_install_clicked)
        toolbar.insert(btn_install, -1)

        btn_add_app = Gtk.ToolButton.new_from_stock(Gtk.STOCK_ADD)
        btn_add_app.set_label("Add App")
        btn_add_app.connect("clicked", self.on_add_app_clicked)
        toolbar.insert(btn_add_app, -1)

        btn_remove_app = Gtk.ToolButton.new_from_stock(Gtk.STOCK_REMOVE)
        btn_remove_app.set_label("Remove App")
        btn_remove_app.connect("clicked", self.on_remove_app_clicked)
        toolbar.insert(btn_remove_app, -1)

        toolbar.insert(Gtk.SeparatorToolItem(), -1)

        btn_settings = Gtk.ToolButton.new_from_stock(Gtk.STOCK_PREFERENCES)
        btn_settings.set_label("Settings")
        btn_settings.connect("clicked", self.on_settings_clicked)
        toolbar.insert(btn_settings, -1)

        spacer = Gtk.SeparatorToolItem()
        spacer.set_expand(True)
        spacer.set_draw(False)
        toolbar.insert(spacer, -1)

        self.status_item = Gtk.ToolItem()
        status_box = Gtk.HBox(spacing=5)
        self.status_icon = Gtk.Image.new_from_icon_name("network-offline", Gtk.IconSize.SMALL_TOOLBAR)
        self.status_label = Gtk.Label(label="Disconnected")
        status_box.pack_start(self.status_icon, False, False, 0)
        status_box.pack_start(self.status_label, False, False, 0)
        self.status_item.add(status_box)
        toolbar.insert(self.status_item, -1)

    def create_sidebar(self, parent):
        sidebar_vbox = Gtk.VBox(spacing=5)
        sidebar_vbox.set_size_request(250, -1)
        parent.pack1(sidebar_vbox, False, False)
        search_frame = Gtk.Frame(label="Search")
        sidebar_vbox.pack_start(search_frame, False, False, 0)
        search_vbox = Gtk.VBox(spacing=5, margin_top=5, margin_bottom=5, margin_left=5, margin_right=5)
        search_frame.add(search_vbox)
        self.search_entry = Gtk.SearchEntry()
        self.search_entry.set_placeholder_text("Search applications...")
        self.search_entry.connect("search-changed", self.on_search_changed)
        search_vbox.pack_start(self.search_entry, False, False, 0)

    def create_main_area(self, parent):
        main_vbox = Gtk.VBox(spacing=0)
        parent.pack2(main_vbox, True, False)
        apps_frame = Gtk.Frame(label="Applications")
        main_vbox.pack_start(apps_frame, True, True, 0)
        self.apps_store = Gtk.ListStore(str, str, str, str, object)
        self.apps_view = Gtk.TreeView(model=self.apps_store)
        self.apps_view.set_rules_hint(True)
        self.apps_view.set_search_column(0)
        self.apps_view.get_selection().connect("changed", self.on_app_selection_changed)
        for i, title in enumerate(["Application", "Publisher", "Version", "Path"]):
            renderer = Gtk.CellRendererText()
            col = Gtk.TreeViewColumn(title, renderer, text=i)
            col.set_resizable(True)
            col.set_min_width(100)
            self.apps_view.append_column(col)
        apps_scrolled = Gtk.ScrolledWindow()
        apps_scrolled.add(self.apps_view)
        apps_frame.add(apps_scrolled)

    def create_status_bar(self, parent):
        self.status_bar = Gtk.Statusbar()
        self.status_context_id = self.status_bar.get_context_id("main")
        parent.pack_start(self.status_bar, False, False, 0)
        self.status_bar.push(self.status_context_id, "Ready")

    def setup_styles(self):
        css_provider = Gtk.CssProvider()
        css_data = ".error-text { color: #cc0000; }"
        css_provider.load_from_data(css_data.encode())
        screen = Gdk.Screen.get_default()
        Gtk.StyleContext.add_provider_for_screen(screen, css_provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def on_core_event(self, message: str, level: str):
        GLib.idle_add(self.append_log, message, level)

    def append_log(self, message: str, level: str = 'info'):
        print(f"[{level}] {message}")

    def update_status_display(self, status: ServerStatus):
        if status.connected:
            self.status_icon.set_from_icon_name("network-transmit-receive", Gtk.IconSize.SMALL_TOOLBAR)
            self.status_label.set_text("Connected")
        else:
            self.status_icon.set_from_icon_name("network-offline", Gtk.IconSize.SMALL_TOOLBAR)
            self.status_label.set_text("Disconnected")

    def update_apps_list(self, apps: List[RemoteApp], search_term: str = ""):
        self.apps_store.clear()
        self.current_apps = apps
        for app in apps:
            self.apps_store.append([app.name, getattr(app, 'publisher', ''), getattr(app, 'version', ''), app.path, app])

    def start_status_monitor(self):
        def monitor_loop():
            while True:
                status = self.core.check_connection()
                GLib.idle_add(self.update_status_display, status)
                time.sleep(30)
        threading.Thread(target=monitor_loop, daemon=True).start()

    def refresh_apps(self):
        def fetch_apps():
            apps = self.core.fetch_remoteapps(use_cache=False)
            GLib.idle_add(self.update_apps_list, apps, self.search_entry.get_text())
        threading.Thread(target=fetch_apps, daemon=True).start()

    def on_quit(self, widget): Gtk.main_quit()
    def on_refresh_clicked(self, widget): self.refresh_apps()

    def on_app_selection_changed(self, selection):
        has_selection = selection.get_selected()[1] is not None
        self.launch_btn.set_sensitive(has_selection)
        self.launch_file_btn.set_sensitive(has_selection)

    def on_launch_clicked(self, widget): self.launch_selected_app()
    def on_launch_with_file_clicked(self, widget):
        dialog = Gtk.FileChooserDialog("Select file to open", self.window, Gtk.FileChooserAction.OPEN,
            (Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OPEN, Gtk.ResponseType.OK))
        if dialog.run() == Gtk.ResponseType.OK:
            self.launch_selected_app(dialog.get_filename())
        dialog.destroy()

    def launch_selected_app(self, file_path: str = None):
        model, tree_iter = self.apps_view.get_selection().get_selected()
        if tree_iter:
            app = model[tree_iter][4]
            threading.Thread(target=self.core.launch_with_freerdp, args=(app.path, file_path), daemon=True).start()

    def on_install_clicked(self, widget):
        dialog = Gtk.FileChooserDialog("Select installer file (Cancel for remote path entry)", self.window,
            Gtk.FileChooserAction.OPEN, (Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OPEN, Gtk.ResponseType.OK))
        installer_path = None
        if dialog.run() == Gtk.ResponseType.OK:
            installer_path = dialog.get_filename()
        dialog.destroy()

        # If cancelled, prompt for remote path
        if not installer_path:
            remote_dialog = Gtk.Dialog(title="Enter server-side installer path", transient_for=self.window, flags=0)
            remote_dialog.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OK, Gtk.ResponseType.OK)
            entry = Gtk.Entry()
            box = remote_dialog.get_content_area()
            box.add(Gtk.Label(label="Path to installer on server (e.g., C:\\path\\setup.exe):"))
            box.add(entry)
            remote_dialog.show_all()
            if remote_dialog.run() == Gtk.ResponseType.OK:
                installer_path = entry.get_text().strip()
            remote_dialog.destroy()

        if not installer_path: return

        def install_flow():
            before_apps = {a.name for a in self.core.fetch_available_apps(use_cache=False)}
            resp = self.core.install_software(installer_path)
            temp_name = resp.get('TemporaryRemoteAppName')
            if temp_name:
                try:
                    self.core.launch_with_freerdp(temp_name)
                finally:
                    self.core.cleanup_temporary_remoteapp(temp_name)
            after_apps = {a.name for a in self.core.fetch_available_apps(use_cache=False)}
            new_apps = list(after_apps - before_apps)
            if len(new_apps) == 1:
                new_app_obj = self.core.get_app_by_name(new_apps[0], search_available=True)
                if new_app_obj:
                    self.core.add_remoteapp(new_app_obj.name, new_app_obj.path)
            else:
                self.append_log("No app automatically added. Use 'Add App'.", "warning")
            self.refresh_apps()

        threading.Thread(target=install_flow, daemon=True).start()

    def on_add_app_clicked(self, widget):
        apps = self.core.fetch_available_apps(use_cache=False)
        if not apps:
            self.append_log("No available apps found.", "error"); return
        dialog = Gtk.Dialog(title="Select App(s) to Add", transient_for=self.window, flags=0)
        dialog.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OK, Gtk.ResponseType.OK)
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_size_request(300, 200)
        store = Gtk.ListStore(str, object)
        for app in apps:
            store.append([app.name, app])
        treeview = Gtk.TreeView(model=store)
        renderer = Gtk.CellRendererText()
        treeview.append_column(Gtk.TreeViewColumn("Application", renderer, text=0))
        select = treeview.get_selection()
        select.set_mode(Gtk.SelectionMode.MULTIPLE)
        scrolled.add(treeview)
        box = dialog.get_content_area()
        box.pack_start(scrolled, True, True, 0)
        dialog.show_all()
        if dialog.run() == Gtk.ResponseType.OK:
            model, paths = select.get_selected_rows()
            for path in paths:
                app_obj = model[path][1]
                self.core.add_remoteapp(app_obj.name, app_obj.path)
            self.refresh_apps()
        dialog.destroy()

    def on_remove_app_clicked(self, widget):
        model, tree_iter = self.apps_view.get_selection().get_selected()
        if not tree_iter: return
        app = model[tree_iter][4]
        confirm = Gtk.MessageDialog(transient_for=self.window, flags=0,
            message_type=Gtk.MessageType.QUESTION, buttons=Gtk.ButtonsType.YES_NO,
            text=f"Remove RemoteApp '{app.name}'?")
        res = confirm.run()
        confirm.destroy()
        if res == Gtk.ResponseType.YES:
            self.core.remove_remoteapp(app.name)
            self.refresh_apps()

    def on_search_changed(self, widget):
        if self.search_timeout_id:
            GLib.source_remove(self.search_timeout_id)
        self.search_timeout_id = GLib.timeout_add(300, self.perform_search)

    def perform_search(self):
        self.update_apps_list(self.current_apps, self.search_entry.get_text())
        self.search_timeout_id = None
        return False

    def on_settings_clicked(self, widget):
        dialog = SettingsDialog(self.window, self.core)
        if dialog.run() == Gtk.ResponseType.OK:
            dialog.save_changes()
            self.start_status_monitor()
            self.refresh_apps()
        dialog.destroy()

    def run(self):
        self.window.show_all()
        Gtk.main()

def main():
    GObject.threads_init()
    app = RemoteAppGUI()
    app.run()

if __name__ == '__main__':
    main()
