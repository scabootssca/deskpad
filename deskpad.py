#!/usr/bin/python3
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <http://www.gnu.org/licenses/>.
# Original by: Jason Richards ~2011
# Enhanced note-taking version: 2024

import os
import sqlite3
import json
import html
from datetime import datetime

import gi
gi.require_version('Gtk', '3.0')
gi.require_version('Pango', '1.0')

from gi.repository import Gtk, Gdk, GObject, GLib, Pango


class NoteDatabase:
    """Handles all database operations for notes storage."""

    def __init__(self, db_path):
        self.db_path = db_path
        self.conn = sqlite3.connect(db_path)
        self.conn.row_factory = sqlite3.Row
        self._create_tables()
        self._migrate_old_data()

    def _create_tables(self):
        """Create database tables if they don't exist."""
        cursor = self.conn.cursor()

        # Notes table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL DEFAULT 'Untitled',
                content TEXT NOT NULL DEFAULT '',
                category TEXT DEFAULT '',
                tags TEXT DEFAULT '',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                modified_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                is_pinned INTEGER DEFAULT 0,
                is_archived INTEGER DEFAULT 0,
                is_trashed INTEGER DEFAULT 0,
                color TEXT DEFAULT '#FFFFFF'
            )
        ''')

        # Settings table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT
            )
        ''')

        # Categories table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS categories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT UNIQUE NOT NULL,
                color TEXT DEFAULT '#3498db'
            )
        ''')

        self.conn.commit()

    def _migrate_old_data(self):
        """Migrate data from old deskpad.txt if it exists."""
        old_path = '%s/deskpad.txt' % GLib.get_user_data_dir()
        if os.path.exists(old_path):
            cursor = self.conn.cursor()
            cursor.execute('SELECT COUNT(*) FROM notes')
            if cursor.fetchone()[0] == 0:
                with open(old_path, 'r') as f:
                    content = f.read()
                    if content.strip():
                        self.create_note('Imported Notes', content)

    def create_note(self, title='Untitled', content='', category='', tags=''):
        """Create a new note and return its ID."""
        cursor = self.conn.cursor()
        cursor.execute('''
            INSERT INTO notes (title, content, category, tags)
            VALUES (?, ?, ?, ?)
        ''', (title, content, category, tags))
        self.conn.commit()
        return cursor.lastrowid

    def update_note(self, note_id, **kwargs):
        """Update a note with the given fields."""
        allowed_fields = ['title', 'content', 'category', 'tags', 'is_pinned',
                         'is_archived', 'is_trashed', 'color']
        updates = []
        values = []

        for field, value in kwargs.items():
            if field in allowed_fields:
                updates.append(f'{field} = ?')
                values.append(value)

        if updates:
            updates.append('modified_at = CURRENT_TIMESTAMP')
            values.append(note_id)

            cursor = self.conn.cursor()
            cursor.execute(f'''
                UPDATE notes SET {', '.join(updates)}
                WHERE id = ?
            ''', values)
            self.conn.commit()

    def delete_note(self, note_id, permanent=False):
        """Delete a note (move to trash or permanently delete)."""
        cursor = self.conn.cursor()
        if permanent:
            cursor.execute('DELETE FROM notes WHERE id = ?', (note_id,))
        else:
            cursor.execute('UPDATE notes SET is_trashed = 1 WHERE id = ?', (note_id,))
        self.conn.commit()

    def restore_note(self, note_id):
        """Restore a note from trash."""
        cursor = self.conn.cursor()
        cursor.execute('UPDATE notes SET is_trashed = 0 WHERE id = ?', (note_id,))
        self.conn.commit()

    def get_note(self, note_id):
        """Get a single note by ID."""
        cursor = self.conn.cursor()
        cursor.execute('SELECT * FROM notes WHERE id = ?', (note_id,))
        return cursor.fetchone()

    def get_all_notes(self, include_archived=False, include_trashed=False, search_query=''):
        """Get all notes with optional filtering."""
        cursor = self.conn.cursor()

        conditions = []
        params = []

        if not include_trashed:
            conditions.append('is_trashed = 0')
        if not include_archived:
            conditions.append('is_archived = 0')

        if search_query:
            conditions.append('(title LIKE ? OR content LIKE ? OR tags LIKE ?)')
            search_term = f'%{search_query}%'
            params.extend([search_term, search_term, search_term])

        where_clause = ' AND '.join(conditions) if conditions else '1=1'

        cursor.execute(f'''
            SELECT * FROM notes
            WHERE {where_clause}
            ORDER BY is_pinned DESC, modified_at DESC
        ''', params)

        return cursor.fetchall()

    def get_notes_by_category(self, category):
        """Get notes filtered by category."""
        cursor = self.conn.cursor()
        cursor.execute('''
            SELECT * FROM notes
            WHERE category = ? AND is_trashed = 0
            ORDER BY is_pinned DESC, modified_at DESC
        ''', (category,))
        return cursor.fetchall()

    def get_trashed_notes(self):
        """Get all trashed notes."""
        cursor = self.conn.cursor()
        cursor.execute('''
            SELECT * FROM notes WHERE is_trashed = 1
            ORDER BY modified_at DESC
        ''')
        return cursor.fetchall()

    def empty_trash(self):
        """Permanently delete all trashed notes."""
        cursor = self.conn.cursor()
        cursor.execute('DELETE FROM notes WHERE is_trashed = 1')
        self.conn.commit()

    def get_categories(self):
        """Get all unique categories from notes."""
        cursor = self.conn.cursor()
        cursor.execute('''
            SELECT DISTINCT category FROM notes
            WHERE category != '' AND is_trashed = 0
        ''')
        return [row[0] for row in cursor.fetchall()]

    def get_setting(self, key, default=None):
        """Get a setting value."""
        cursor = self.conn.cursor()
        cursor.execute('SELECT value FROM settings WHERE key = ?', (key,))
        row = cursor.fetchone()
        return row[0] if row else default

    def set_setting(self, key, value):
        """Set a setting value."""
        cursor = self.conn.cursor()
        cursor.execute('''
            INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)
        ''', (key, value))
        self.conn.commit()

    def close(self):
        """Close the database connection."""
        self.conn.close()


class FormattingToolbar(Gtk.Toolbar):
    """Toolbar for text formatting options."""

    def __init__(self, text_view):
        super().__init__()
        self.text_view = text_view
        self.text_buffer = text_view.get_buffer()
        self._setup_tags()
        self._create_toolbar()

    def _setup_tags(self):
        """Create text tags for formatting."""
        tag_table = self.text_buffer.get_tag_table()

        # Bold tag
        bold_tag = Gtk.TextTag.new('bold')
        bold_tag.set_property('weight', Pango.Weight.BOLD)
        tag_table.add(bold_tag)

        # Italic tag
        italic_tag = Gtk.TextTag.new('italic')
        italic_tag.set_property('style', Pango.Style.ITALIC)
        tag_table.add(italic_tag)

        # Underline tag
        underline_tag = Gtk.TextTag.new('underline')
        underline_tag.set_property('underline', Pango.Underline.SINGLE)
        tag_table.add(underline_tag)

        # Strikethrough tag
        strike_tag = Gtk.TextTag.new('strikethrough')
        strike_tag.set_property('strikethrough', True)
        tag_table.add(strike_tag)

        # Heading tags
        for i in range(1, 4):
            heading_tag = Gtk.TextTag.new(f'heading{i}')
            heading_tag.set_property('weight', Pango.Weight.BOLD)
            heading_tag.set_property('scale', 1.5 - (i - 1) * 0.2)
            tag_table.add(heading_tag)

        # Code tag
        code_tag = Gtk.TextTag.new('code')
        code_tag.set_property('family', 'monospace')
        code_tag.set_property('background', '#f4f4f4')
        tag_table.add(code_tag)

        # Highlight tag
        highlight_tag = Gtk.TextTag.new('highlight')
        highlight_tag.set_property('background', '#ffff00')
        tag_table.add(highlight_tag)

    def _create_toolbar(self):
        """Create toolbar buttons."""
        # Bold button
        bold_btn = Gtk.ToolButton()
        bold_btn.set_icon_name('format-text-bold')
        bold_btn.set_tooltip_text('Bold (Ctrl+B)')
        bold_btn.connect('clicked', lambda x: self._toggle_tag('bold'))
        self.add(bold_btn)

        # Italic button
        italic_btn = Gtk.ToolButton()
        italic_btn.set_icon_name('format-text-italic')
        italic_btn.set_tooltip_text('Italic (Ctrl+I)')
        italic_btn.connect('clicked', lambda x: self._toggle_tag('italic'))
        self.add(italic_btn)

        # Underline button
        underline_btn = Gtk.ToolButton()
        underline_btn.set_icon_name('format-text-underline')
        underline_btn.set_tooltip_text('Underline (Ctrl+U)')
        underline_btn.connect('clicked', lambda x: self._toggle_tag('underline'))
        self.add(underline_btn)

        # Strikethrough button
        strike_btn = Gtk.ToolButton()
        strike_btn.set_icon_name('format-text-strikethrough')
        strike_btn.set_tooltip_text('Strikethrough')
        strike_btn.connect('clicked', lambda x: self._toggle_tag('strikethrough'))
        self.add(strike_btn)

        self.add(Gtk.SeparatorToolItem())

        # Bullet list button
        bullet_btn = Gtk.ToolButton()
        bullet_btn.set_icon_name('view-list-bullet')
        bullet_btn.set_tooltip_text('Bullet List')
        bullet_btn.connect('clicked', self._insert_bullet)
        self.add(bullet_btn)

        # Numbered list button
        number_btn = Gtk.ToolButton()
        number_btn.set_icon_name('view-list-ordered')
        number_btn.set_tooltip_text('Numbered List')
        number_btn.connect('clicked', self._insert_numbered)
        self.add(number_btn)

        self.add(Gtk.SeparatorToolItem())

        # Code button
        code_btn = Gtk.ToolButton()
        code_btn.set_icon_name('text-x-generic')
        code_btn.set_tooltip_text('Code')
        code_btn.connect('clicked', lambda x: self._toggle_tag('code'))
        self.add(code_btn)

        # Highlight button
        highlight_btn = Gtk.ToolButton()
        highlight_btn.set_icon_name('edit-select-all')
        highlight_btn.set_tooltip_text('Highlight')
        highlight_btn.connect('clicked', lambda x: self._toggle_tag('highlight'))
        self.add(highlight_btn)

        self.add(Gtk.SeparatorToolItem())

        # Heading dropdown
        heading_store = Gtk.ListStore(str, str)
        heading_store.append(['Normal', 'normal'])
        heading_store.append(['Heading 1', 'heading1'])
        heading_store.append(['Heading 2', 'heading2'])
        heading_store.append(['Heading 3', 'heading3'])

        heading_combo = Gtk.ComboBox.new_with_model(heading_store)
        renderer = Gtk.CellRendererText()
        heading_combo.pack_start(renderer, True)
        heading_combo.add_attribute(renderer, 'text', 0)
        heading_combo.set_active(0)
        heading_combo.connect('changed', self._on_heading_changed)

        tool_item = Gtk.ToolItem()
        tool_item.add(heading_combo)
        self.add(tool_item)

    def _toggle_tag(self, tag_name):
        """Toggle a formatting tag on selected text."""
        bounds = self.text_buffer.get_selection_bounds()
        if bounds:
            start, end = bounds
            if start.has_tag(self.text_buffer.get_tag_table().lookup(tag_name)):
                self.text_buffer.remove_tag_by_name(tag_name, start, end)
            else:
                self.text_buffer.apply_tag_by_name(tag_name, start, end)

    def _insert_bullet(self, button):
        """Insert a bullet point at cursor."""
        cursor = self.text_buffer.get_insert()
        iter_pos = self.text_buffer.get_iter_at_mark(cursor)
        self.text_buffer.insert(iter_pos, '\n  * ')

    def _insert_numbered(self, button):
        """Insert a numbered list item."""
        cursor = self.text_buffer.get_insert()
        iter_pos = self.text_buffer.get_iter_at_mark(cursor)
        self.text_buffer.insert(iter_pos, '\n  1. ')

    def _on_heading_changed(self, combo):
        """Apply heading style to selected text."""
        tree_iter = combo.get_active_iter()
        if tree_iter:
            model = combo.get_model()
            tag_name = model[tree_iter][1]

            bounds = self.text_buffer.get_selection_bounds()
            if bounds:
                start, end = bounds
                # Remove other heading tags first
                for i in range(1, 4):
                    self.text_buffer.remove_tag_by_name(f'heading{i}', start, end)

                if tag_name != 'normal':
                    self.text_buffer.apply_tag_by_name(tag_name, start, end)

    def apply_formatting(self, tag_name):
        """Apply formatting (called from keyboard shortcuts)."""
        self._toggle_tag(tag_name)


class SettingsDialog(Gtk.Dialog):
    """Settings dialog for application preferences."""

    def __init__(self, parent, db):
        super().__init__(title='Settings', parent=parent, flags=0)
        self.db = db
        self.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
                        Gtk.STOCK_OK, Gtk.ResponseType.OK)

        self.set_default_size(400, 300)

        content_area = self.get_content_area()
        content_area.set_spacing(10)
        content_area.set_margin_start(10)
        content_area.set_margin_end(10)
        content_area.set_margin_top(10)
        content_area.set_margin_bottom(10)

        # Appearance section
        appearance_frame = Gtk.Frame(label='Appearance')
        appearance_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        appearance_box.set_margin_start(10)
        appearance_box.set_margin_end(10)
        appearance_box.set_margin_top(10)
        appearance_box.set_margin_bottom(10)

        # Font size
        font_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        font_label = Gtk.Label(label='Font Size:')
        self.font_spin = Gtk.SpinButton.new_with_range(8, 24, 1)
        current_font_size = int(db.get_setting('font_size', '12'))
        self.font_spin.set_value(current_font_size)
        font_box.pack_start(font_label, False, False, 0)
        font_box.pack_start(self.font_spin, True, True, 0)
        appearance_box.pack_start(font_box, False, False, 0)

        # Window opacity
        opacity_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        opacity_label = Gtk.Label(label='Window Opacity:')
        self.opacity_scale = Gtk.Scale.new_with_range(
            Gtk.Orientation.HORIZONTAL, 0.3, 1.0, 0.1)
        current_opacity = float(db.get_setting('opacity', '0.95'))
        self.opacity_scale.set_value(current_opacity)
        opacity_box.pack_start(opacity_label, False, False, 0)
        opacity_box.pack_start(self.opacity_scale, True, True, 0)
        appearance_box.pack_start(opacity_box, False, False, 0)

        # Window width
        width_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        width_label = Gtk.Label(label='Window Width:')
        self.width_spin = Gtk.SpinButton.new_with_range(300, 800, 25)
        current_width = int(db.get_setting('window_width', '450'))
        self.width_spin.set_value(current_width)
        width_box.pack_start(width_label, False, False, 0)
        width_box.pack_start(self.width_spin, True, True, 0)
        appearance_box.pack_start(width_box, False, False, 0)

        appearance_frame.add(appearance_box)
        content_area.pack_start(appearance_frame, False, False, 0)

        # Behavior section
        behavior_frame = Gtk.Frame(label='Behavior')
        behavior_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        behavior_box.set_margin_start(10)
        behavior_box.set_margin_end(10)
        behavior_box.set_margin_top(10)
        behavior_box.set_margin_bottom(10)

        # Auto-save
        self.autosave_check = Gtk.CheckButton(label='Auto-save notes')
        autosave = db.get_setting('autosave', 'true') == 'true'
        self.autosave_check.set_active(autosave)
        behavior_box.pack_start(self.autosave_check, False, False, 0)

        # Show in taskbar
        self.taskbar_check = Gtk.CheckButton(label='Show in taskbar')
        show_taskbar = db.get_setting('show_taskbar', 'false') == 'true'
        self.taskbar_check.set_active(show_taskbar)
        behavior_box.pack_start(self.taskbar_check, False, False, 0)

        behavior_frame.add(behavior_box)
        content_area.pack_start(behavior_frame, False, False, 0)

        self.show_all()

    def get_settings(self):
        """Return the current settings values."""
        return {
            'font_size': str(int(self.font_spin.get_value())),
            'opacity': str(self.opacity_scale.get_value()),
            'window_width': str(int(self.width_spin.get_value())),
            'autosave': 'true' if self.autosave_check.get_active() else 'false',
            'show_taskbar': 'true' if self.taskbar_check.get_active() else 'false'
        }


class ExportDialog(Gtk.Dialog):
    """Dialog for exporting notes."""

    def __init__(self, parent, note):
        super().__init__(title='Export Note', parent=parent, flags=0)
        self.note = note
        self.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
                        Gtk.STOCK_SAVE, Gtk.ResponseType.OK)

        self.set_default_size(300, 150)

        content_area = self.get_content_area()
        content_area.set_spacing(10)
        content_area.set_margin_start(10)
        content_area.set_margin_end(10)
        content_area.set_margin_top(10)
        content_area.set_margin_bottom(10)

        # Format selection
        format_label = Gtk.Label(label='Export Format:')
        content_area.pack_start(format_label, False, False, 0)

        self.format_combo = Gtk.ComboBoxText()
        self.format_combo.append('txt', 'Plain Text (.txt)')
        self.format_combo.append('md', 'Markdown (.md)')
        self.format_combo.append('html', 'HTML (.html)')
        self.format_combo.set_active(0)
        content_area.pack_start(self.format_combo, False, False, 0)

        self.show_all()

    def get_format(self):
        """Get selected export format."""
        return self.format_combo.get_active_id()

    def export_note(self, filepath):
        """Export note to file in selected format."""
        format_type = self.get_format()
        title = self.note['title']
        content = self.note['content']

        if format_type == 'txt':
            with open(filepath, 'w') as f:
                f.write(f'{title}\n{"="*len(title)}\n\n{content}')

        elif format_type == 'md':
            with open(filepath, 'w') as f:
                f.write(f'# {title}\n\n{content}')

        elif format_type == 'html':
            escaped_content = html.escape(content).replace('\n', '<br>\n')
            html_content = f'''<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <title>{html.escape(title)}</title>
    <style>
        body {{ font-family: Arial, sans-serif; margin: 40px; }}
        h1 {{ color: #333; }}
        .content {{ line-height: 1.6; }}
    </style>
</head>
<body>
    <h1>{html.escape(title)}</h1>
    <div class="content">{escaped_content}</div>
</body>
</html>'''
            with open(filepath, 'w') as f:
                f.write(html_content)


class NoteListRow(Gtk.ListBoxRow):
    """Custom list row for displaying note preview."""

    def __init__(self, note):
        super().__init__()
        self.note_id = note['id']

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        box.set_margin_start(8)
        box.set_margin_end(8)
        box.set_margin_top(6)
        box.set_margin_bottom(6)

        # Title with pin indicator
        title_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)

        if note['is_pinned']:
            pin_icon = Gtk.Image.new_from_icon_name('bookmark-new', Gtk.IconSize.SMALL_TOOLBAR)
            title_box.pack_start(pin_icon, False, False, 3)

        title_label = Gtk.Label(label=note['title'] or 'Untitled')
        title_label.set_xalign(0)
        title_label.set_ellipsize(Pango.EllipsizeMode.END)
        title_label.get_style_context().add_class('title')
        title_box.pack_start(title_label, True, True, 0)

        box.pack_start(title_box, False, False, 0)

        # Preview text
        preview_text = note['content'][:100].replace('\n', ' ') if note['content'] else 'Empty note'
        preview_label = Gtk.Label(label=preview_text)
        preview_label.set_xalign(0)
        preview_label.set_ellipsize(Pango.EllipsizeMode.END)
        preview_label.set_opacity(0.6)
        box.pack_start(preview_label, False, False, 0)

        # Metadata (date, category)
        meta_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)

        date_str = note['modified_at'][:10] if note['modified_at'] else ''
        date_label = Gtk.Label(label=date_str)
        date_label.set_opacity(0.4)
        meta_box.pack_start(date_label, False, False, 0)

        if note['category']:
            cat_label = Gtk.Label(label=note['category'])
            cat_label.set_opacity(0.5)
            meta_box.pack_end(cat_label, False, False, 0)

        box.pack_start(meta_box, False, False, 0)

        self.add(box)


class DeskpadWindow(Gtk.Window):
    """Main application window - Enhanced Note-Taking App."""

    def __init__(self):
        Gtk.Window.__init__(self)

        # Initialize database
        db_path = os.path.join(GLib.get_user_data_dir(), 'deskpad.db')
        self.db = NoteDatabase(db_path)

        # Current note tracking
        self.current_note_id = None
        self.is_modified = False

        # Load settings
        self._load_settings()

        # Setup window
        self._setup_window()
        self._setup_ui()
        self._setup_keyboard_shortcuts()

        # Load notes
        self._refresh_note_list()

        # Select first note or create new one
        notes = self.db.get_all_notes()
        if notes:
            self._select_note(notes[0]['id'])
        else:
            self._new_note()

        self.show_all()
        self.set_opacity(float(self.db.get_setting('opacity', '0.95')))

    def _load_settings(self):
        """Load application settings from database."""
        self.font_size = int(self.db.get_setting('font_size', '12'))
        self.window_width = int(self.db.get_setting('window_width', '450'))
        self.autosave = self.db.get_setting('autosave', 'true') == 'true'

    def _setup_window(self):
        """Configure window properties."""
        monitorNum = 0
        corner = 1
        spacing = (20, 40)
        size = (self.window_width, 800)

        self.set_size_request(*size)
        self.resize(*size)

        # Get monitor dimensions
        display = Gdk.Display.get_default()
        monitor = display.get_monitor(monitorNum)
        dimensions = monitor.get_workarea()

        # Calculate position (top-right corner)
        if corner == 1:
            xPos = dimensions.x + dimensions.width - spacing[0] - size[0]
            yPos = dimensions.y + spacing[1]
        else:
            xPos = dimensions.x + spacing[0]
            yPos = dimensions.y + spacing[1]

        self.move(xPos, yPos)

        # Window properties
        show_taskbar = self.db.get_setting('show_taskbar', 'false') == 'true'
        self.set_decorated(True)
        self.set_resizable(True)
        self.set_title("Deskpad - Notes")
        self.set_role("deskpad")
        self.set_skip_taskbar_hint(not show_taskbar)
        self.set_skip_pager_hint(True)
        self.stick()

        self.connect('delete-event', self._on_delete)
        self.connect('focus-out-event', self._on_focus_out)

    def _setup_ui(self):
        """Create the main UI layout."""
        # Main container
        main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)

        # Header bar with actions
        header = Gtk.HeaderBar()
        header.set_show_close_button(True)
        header.set_title("Deskpad")
        header.set_subtitle("Notes")

        # New note button
        new_btn = Gtk.Button.new_from_icon_name('document-new', Gtk.IconSize.BUTTON)
        new_btn.set_tooltip_text('New Note (Ctrl+N)')
        new_btn.connect('clicked', lambda x: self._new_note())
        header.pack_start(new_btn)

        # Menu button
        menu_btn = Gtk.MenuButton()
        menu_btn.set_image(Gtk.Image.new_from_icon_name('open-menu-symbolic', Gtk.IconSize.BUTTON))

        # Create menu
        menu = Gtk.Menu()

        export_item = Gtk.MenuItem(label='Export Note')
        export_item.connect('activate', lambda x: self._export_note())
        menu.append(export_item)

        menu.append(Gtk.SeparatorMenuItem())

        trash_item = Gtk.MenuItem(label='View Trash')
        trash_item.connect('activate', lambda x: self._show_trash())
        menu.append(trash_item)

        empty_trash_item = Gtk.MenuItem(label='Empty Trash')
        empty_trash_item.connect('activate', lambda x: self._empty_trash())
        menu.append(empty_trash_item)

        menu.append(Gtk.SeparatorMenuItem())

        settings_item = Gtk.MenuItem(label='Settings')
        settings_item.connect('activate', lambda x: self._show_settings())
        menu.append(settings_item)

        about_item = Gtk.MenuItem(label='About')
        about_item.connect('activate', lambda x: self._show_about())
        menu.append(about_item)

        menu.show_all()
        menu_btn.set_popup(menu)
        header.pack_end(menu_btn)

        self.set_titlebar(header)

        # Content paned view
        paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)

        # Left sidebar - Note list
        sidebar_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        sidebar_box.set_size_request(150, -1)

        # Search entry
        self.search_entry = Gtk.SearchEntry()
        self.search_entry.set_placeholder_text('Search notes...')
        self.search_entry.connect('search-changed', self._on_search_changed)
        sidebar_box.pack_start(self.search_entry, False, False, 5)

        # Category filter
        self.category_combo = Gtk.ComboBoxText()
        self.category_combo.append('all', 'All Categories')
        self.category_combo.set_active(0)
        self.category_combo.connect('changed', self._on_category_changed)
        sidebar_box.pack_start(self.category_combo, False, False, 5)

        # Note list
        scrolled_list = Gtk.ScrolledWindow()
        scrolled_list.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        self.note_list = Gtk.ListBox()
        self.note_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.note_list.connect('row-selected', self._on_note_selected)
        scrolled_list.add(self.note_list)

        sidebar_box.pack_start(scrolled_list, True, True, 0)
        paned.add1(sidebar_box)

        # Right side - Note editor
        editor_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)

        # Note title entry
        self.title_entry = Gtk.Entry()
        self.title_entry.set_placeholder_text('Note title...')
        self.title_entry.connect('changed', self._on_content_changed)
        editor_box.pack_start(self.title_entry, False, False, 5)

        # Tags and category row
        meta_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)

        # Category entry
        cat_label = Gtk.Label(label='Category:')
        self.category_entry = Gtk.Entry()
        self.category_entry.set_placeholder_text('category')
        self.category_entry.set_width_chars(12)
        self.category_entry.connect('changed', self._on_content_changed)
        meta_box.pack_start(cat_label, False, False, 0)
        meta_box.pack_start(self.category_entry, False, False, 0)

        # Tags entry
        tags_label = Gtk.Label(label='Tags:')
        self.tags_entry = Gtk.Entry()
        self.tags_entry.set_placeholder_text('tag1, tag2, ...')
        self.tags_entry.connect('changed', self._on_content_changed)
        meta_box.pack_start(tags_label, False, False, 5)
        meta_box.pack_start(self.tags_entry, True, True, 0)

        # Pin button
        self.pin_btn = Gtk.ToggleButton()
        self.pin_btn.set_image(Gtk.Image.new_from_icon_name('bookmark-new', Gtk.IconSize.BUTTON))
        self.pin_btn.set_tooltip_text('Pin Note')
        self.pin_btn.connect('toggled', self._on_pin_toggled)
        meta_box.pack_end(self.pin_btn, False, False, 0)

        # Delete button
        delete_btn = Gtk.Button()
        delete_btn.set_image(Gtk.Image.new_from_icon_name('user-trash', Gtk.IconSize.BUTTON))
        delete_btn.set_tooltip_text('Delete Note')
        delete_btn.connect('clicked', lambda x: self._delete_current_note())
        meta_box.pack_end(delete_btn, False, False, 0)

        editor_box.pack_start(meta_box, False, False, 5)

        # Formatting toolbar
        self.text_view = Gtk.TextView()
        self.text_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.text_view.get_buffer().connect('changed', self._on_content_changed)

        # Apply font size
        font_desc = Pango.FontDescription()
        font_desc.set_size(self.font_size * Pango.SCALE)
        self.text_view.override_font(font_desc)

        self.toolbar = FormattingToolbar(self.text_view)
        editor_box.pack_start(self.toolbar, False, False, 0)

        # Text editor
        scrolled_text = Gtk.ScrolledWindow()
        scrolled_text.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scrolled_text.add(self.text_view)
        editor_box.pack_start(scrolled_text, True, True, 0)

        paned.add2(editor_box)
        paned.set_position(180)

        main_box.pack_start(paned, True, True, 0)
        self.add(main_box)

    def _setup_keyboard_shortcuts(self):
        """Setup keyboard shortcuts."""
        accel_group = Gtk.AccelGroup()
        self.add_accel_group(accel_group)

        # Ctrl+N - New note
        key, mod = Gtk.accelerator_parse('<Control>n')
        accel_group.connect(key, mod, Gtk.AccelFlags.VISIBLE,
                          lambda *args: self._new_note())

        # Ctrl+S - Save note
        key, mod = Gtk.accelerator_parse('<Control>s')
        accel_group.connect(key, mod, Gtk.AccelFlags.VISIBLE,
                          lambda *args: self._save_current_note())

        # Ctrl+F - Focus search
        key, mod = Gtk.accelerator_parse('<Control>f')
        accel_group.connect(key, mod, Gtk.AccelFlags.VISIBLE,
                          lambda *args: self.search_entry.grab_focus())

        # Ctrl+B - Bold
        key, mod = Gtk.accelerator_parse('<Control>b')
        accel_group.connect(key, mod, Gtk.AccelFlags.VISIBLE,
                          lambda *args: self.toolbar.apply_formatting('bold'))

        # Ctrl+I - Italic
        key, mod = Gtk.accelerator_parse('<Control>i')
        accel_group.connect(key, mod, Gtk.AccelFlags.VISIBLE,
                          lambda *args: self.toolbar.apply_formatting('italic'))

        # Ctrl+U - Underline
        key, mod = Gtk.accelerator_parse('<Control>u')
        accel_group.connect(key, mod, Gtk.AccelFlags.VISIBLE,
                          lambda *args: self.toolbar.apply_formatting('underline'))

        # Ctrl+Delete - Delete note
        key, mod = Gtk.accelerator_parse('<Control>Delete')
        accel_group.connect(key, mod, Gtk.AccelFlags.VISIBLE,
                          lambda *args: self._delete_current_note())

    def _refresh_note_list(self, search_query='', category=''):
        """Refresh the note list display."""
        # Clear existing items
        for child in self.note_list.get_children():
            self.note_list.remove(child)

        # Get notes
        if category and category != 'all':
            notes = self.db.get_notes_by_category(category)
        else:
            notes = self.db.get_all_notes(search_query=search_query)

        # Add notes to list
        for note in notes:
            row = NoteListRow(note)
            self.note_list.add(row)

        self.note_list.show_all()

        # Update categories combo
        self._update_categories()

    def _update_categories(self):
        """Update the category filter combo box."""
        current = self.category_combo.get_active_id()

        # Clear and rebuild
        self.category_combo.remove_all()
        self.category_combo.append('all', 'All Categories')

        for category in self.db.get_categories():
            self.category_combo.append(category, category)

        # Restore selection
        if current:
            self.category_combo.set_active_id(current)
        else:
            self.category_combo.set_active(0)

    def _select_note(self, note_id):
        """Select and display a note."""
        # Save current note first
        if self.current_note_id and self.is_modified:
            self._save_current_note()

        note = self.db.get_note(note_id)
        if not note:
            return

        self.current_note_id = note_id

        # Update UI
        self.title_entry.set_text(note['title'] or '')
        self.category_entry.set_text(note['category'] or '')
        self.tags_entry.set_text(note['tags'] or '')
        self.text_view.get_buffer().set_text(note['content'] or '')
        self.pin_btn.set_active(bool(note['is_pinned']))

        self.is_modified = False

        # Select in list
        for row in self.note_list.get_children():
            if row.note_id == note_id:
                self.note_list.select_row(row)
                break

    def _new_note(self):
        """Create a new note."""
        # Save current note first
        if self.current_note_id and self.is_modified:
            self._save_current_note()

        # Create new note
        note_id = self.db.create_note()

        # Refresh and select
        self._refresh_note_list()
        self._select_note(note_id)

        # Focus title
        self.title_entry.grab_focus()

    def _save_current_note(self):
        """Save the current note to database."""
        if not self.current_note_id:
            return

        title = self.title_entry.get_text()
        if not title:
            title = 'Untitled'

        buffer = self.text_view.get_buffer()
        content = buffer.get_text(buffer.get_start_iter(),
                                  buffer.get_end_iter(), True)

        self.db.update_note(
            self.current_note_id,
            title=title,
            content=content,
            category=self.category_entry.get_text(),
            tags=self.tags_entry.get_text(),
            is_pinned=1 if self.pin_btn.get_active() else 0
        )

        self.is_modified = False
        self._refresh_note_list()

        # Re-select the note to update list selection
        for row in self.note_list.get_children():
            if row.note_id == self.current_note_id:
                self.note_list.select_row(row)
                break

    def _delete_current_note(self):
        """Delete the current note (move to trash)."""
        if not self.current_note_id:
            return

        # Confirm deletion
        dialog = Gtk.MessageDialog(
            parent=self,
            flags=0,
            message_type=Gtk.MessageType.QUESTION,
            buttons=Gtk.ButtonsType.YES_NO,
            text="Move note to trash?"
        )
        response = dialog.run()
        dialog.destroy()

        if response == Gtk.ResponseType.YES:
            self.db.delete_note(self.current_note_id)
            self.current_note_id = None
            self._refresh_note_list()

            # Select first remaining note
            notes = self.db.get_all_notes()
            if notes:
                self._select_note(notes[0]['id'])
            else:
                self._new_note()

    def _export_note(self):
        """Export the current note."""
        if not self.current_note_id:
            return

        note = self.db.get_note(self.current_note_id)

        dialog = ExportDialog(self, note)
        response = dialog.run()

        if response == Gtk.ResponseType.OK:
            # Show file chooser
            file_dialog = Gtk.FileChooserDialog(
                title='Save As',
                parent=self,
                action=Gtk.FileChooserAction.SAVE
            )
            file_dialog.add_buttons(
                Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
                Gtk.STOCK_SAVE, Gtk.ResponseType.OK
            )

            format_type = dialog.get_format()
            file_dialog.set_current_name(f"{note['title']}.{format_type}")
            file_dialog.set_do_overwrite_confirmation(True)

            if file_dialog.run() == Gtk.ResponseType.OK:
                dialog.export_note(file_dialog.get_filename())

            file_dialog.destroy()

        dialog.destroy()

    def _show_trash(self):
        """Show trashed notes dialog."""
        dialog = Gtk.Dialog(
            title='Trash',
            parent=self,
            flags=0
        )
        dialog.add_buttons(Gtk.STOCK_CLOSE, Gtk.ResponseType.CLOSE)
        dialog.set_default_size(400, 300)

        content_area = dialog.get_content_area()

        scrolled = Gtk.ScrolledWindow()
        trash_list = Gtk.ListBox()

        trashed_notes = self.db.get_trashed_notes()

        if not trashed_notes:
            label = Gtk.Label(label='Trash is empty')
            content_area.pack_start(label, True, True, 20)
        else:
            for note in trashed_notes:
                row = Gtk.ListBoxRow()
                box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
                box.set_margin_start(10)
                box.set_margin_end(10)
                box.set_margin_top(5)
                box.set_margin_bottom(5)

                label = Gtk.Label(label=note['title'] or 'Untitled')
                label.set_xalign(0)
                box.pack_start(label, True, True, 0)

                restore_btn = Gtk.Button(label='Restore')
                restore_btn.connect('clicked',
                    lambda btn, nid=note['id']: self._restore_note(nid, dialog))
                box.pack_end(restore_btn, False, False, 0)

                row.add(box)
                trash_list.add(row)

            scrolled.add(trash_list)
            content_area.pack_start(scrolled, True, True, 0)

        dialog.show_all()
        dialog.run()
        dialog.destroy()

    def _restore_note(self, note_id, dialog):
        """Restore a note from trash."""
        self.db.restore_note(note_id)
        dialog.destroy()
        self._refresh_note_list()
        self._show_trash()  # Refresh trash dialog

    def _empty_trash(self):
        """Empty the trash permanently."""
        dialog = Gtk.MessageDialog(
            parent=self,
            flags=0,
            message_type=Gtk.MessageType.WARNING,
            buttons=Gtk.ButtonsType.YES_NO,
            text="Permanently delete all trashed notes?"
        )
        dialog.format_secondary_text("This action cannot be undone.")

        response = dialog.run()
        dialog.destroy()

        if response == Gtk.ResponseType.YES:
            self.db.empty_trash()

    def _show_settings(self):
        """Show settings dialog."""
        dialog = SettingsDialog(self, self.db)
        response = dialog.run()

        if response == Gtk.ResponseType.OK:
            settings = dialog.get_settings()
            for key, value in settings.items():
                self.db.set_setting(key, value)

            # Apply settings
            self._load_settings()

            # Update font
            font_desc = Pango.FontDescription()
            font_desc.set_size(self.font_size * Pango.SCALE)
            self.text_view.override_font(font_desc)

            # Update opacity
            opacity = float(self.db.get_setting('opacity', '0.95'))
            self.set_opacity(opacity)

            # Update taskbar hint
            show_taskbar = self.db.get_setting('show_taskbar', 'false') == 'true'
            self.set_skip_taskbar_hint(not show_taskbar)

        dialog.destroy()

    def _show_about(self):
        """Show about dialog."""
        dialog = Gtk.AboutDialog()
        dialog.set_transient_for(self)
        dialog.set_program_name("Deskpad")
        dialog.set_version("2.0")
        dialog.set_comments("A powerful desktop note-taking application")
        dialog.set_copyright("Original by Jason Richards ~2011\nEnhanced 2024")
        dialog.set_license_type(Gtk.License.GPL_3_0)
        dialog.set_website("https://github.com/scabootssca/deskpad")
        dialog.run()
        dialog.destroy()

    def _on_note_selected(self, listbox, row):
        """Handle note selection from list."""
        if row:
            self._select_note(row.note_id)

    def _on_search_changed(self, entry):
        """Handle search query change."""
        query = entry.get_text()
        self._refresh_note_list(search_query=query)

    def _on_category_changed(self, combo):
        """Handle category filter change."""
        category = combo.get_active_id()
        self._refresh_note_list(category=category)

    def _on_content_changed(self, widget):
        """Handle content modification."""
        self.is_modified = True

    def _on_pin_toggled(self, button):
        """Handle pin toggle."""
        self.is_modified = True

    def _on_focus_out(self, widget, event):
        """Handle window focus out - auto-save."""
        if self.autosave and self.is_modified:
            self._save_current_note()

    def _on_delete(self, widget, event):
        """Handle window close."""
        if self.is_modified:
            self._save_current_note()
        self.db.close()
        Gtk.main_quit()
        return False


def main():
    """Main application entry point."""
    # Apply CSS styling
    css_provider = Gtk.CssProvider()
    css = b'''
    .title {
        font-weight: bold;
    }
    '''
    css_provider.load_from_data(css)
    Gtk.StyleContext.add_provider_for_screen(
        Gdk.Screen.get_default(),
        css_provider,
        Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )

    window = DeskpadWindow()

    GLib.set_application_name('deskpad')
    GLib.set_prgname('deskpad')

    Gtk.main()


if __name__ == "__main__":
    main()
