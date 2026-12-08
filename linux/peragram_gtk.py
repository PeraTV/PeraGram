#!/usr/bin/env python3
import json
import sys

import gi

gi.require_version('Gtk', '4.0')
from gi.repository import Gdk, GLib, Gtk

from peragram_service import Service
from telegram_core import search_key
from release_updates import CURRENT, RELEASES
from text_filter import compile_rules


CSS = b'''
window, dialog { background: #0c1015; color: #f1f6f8; }
.card { background: #151e27; border: 1px solid #2b3f4b; border-radius: 27px; padding: 16px; }
.title { font-weight: 800; font-size: 26px; }
.muted { color: #a7bac4; }
button, entry, dropdown, row { border-radius: 15px; }
button, entry { padding: 8px 12px; }
button.accent { background: #c4fa55; color: #142006; font-weight: bold; }
'''


def text(value, css=None):
    label = Gtk.Label(label=value, xalign=0, wrap=True)
    if css:
        label.add_css_class(css)
    return label


def stack(*children, card=False):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    if card:
        box.add_css_class('card')
    for child in children:
        box.append(child)
    return box


def button(title, callback, accent=False):
    control = Gtk.Button(label=title)
    control.connect('clicked', lambda *_: callback())
    if accent:
        control.add_css_class('accent')
    return control


def entry(hint, secret=False):
    return Gtk.Entry(placeholder_text=hint, visibility=not secret)


def dropdown(values):
    return Gtk.DropDown(model=Gtk.StringList.new(values))


class PeraGram(Gtk.Application):
    def __init__(self):
        super().__init__(application_id='br.pera.peragram')
        self.service = Service()
        self.window = None
        self.current = {'source': None, 'target': None}
        self.topics = {}
        self.qr = None
        self.rows = []
        self.busy = False
        self.filter_mode, self.filter_text = 'line', ''

    def do_activate(self):
        if self.window:
            self.window.present()
            return
        Gtk.Settings.get_default().set_property('gtk-application-prefer-dark-theme', True)
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), provider,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.window = Gtk.ApplicationWindow(application=self, title='PeraGram', default_width=930, default_height=730)
        self.window.connect('close-request', self.on_close)
        self.pages = Gtk.Stack()
        self.window.set_child(self.pages)
        self.status = text('Escolha como entrar no Telegram.', 'muted')
        self.connect_buttons = [button('Entrar com QR Code', lambda: self.enter('qr'), True),
                                button('Entrar com celular', lambda: self.enter('phone'))]
        login = stack(text('PeraGram', 'title'), *self.connect_buttons,
                      button('Configuração do aplicativo', self.configure), button('Tutorial', self.help),
                      button('Verificar atualização', self.check_updates), self.status, card=True)
        login.set_halign(Gtk.Align.CENTER)
        login.set_valign(Gtk.Align.CENTER)
        self.pages.add_named(login, 'login')
        self.build_transfer()
        self.pages.set_visible_child_name('login')
        self.window.present()
        GLib.timeout_add(80, self.poll)
        config = json.loads(self.service.configuration())
        if config['configured'] and config['session']:
            self.run('refresh')

    def build_transfer(self):
        header = Gtk.Box(spacing=8)
        self.account = text('Transferir mensagens', 'title')
        self.account.set_hexpand(True)
        header.append(self.account)
        self.refresh = button('Atualizar grupos', lambda: self.run('refresh'))
        header.append(self.refresh)
        header.append(button('Tutorial', self.help))
        header.append(button('Verificar atualização', self.check_updates))

        routes = Gtk.Box(homogeneous=True, spacing=11)
        self.pick = {}
        self.topic_ui = {}
        self.topic_names = {}
        self.new_topic = entry('Nome do novo tópico')
        for key, title in (('source', 'Origem'), ('target', 'Destino')):
            self.pick[key] = button('Buscar grupo ou canal', lambda side=key: self.choose(side))
            self.topic_ui[key] = dropdown([])
            children = [text(title, 'title'), self.pick[key], self.topic_ui[key]]
            if key == 'target':
                children.append(self.new_topic)
            routes.append(stack(*children, card=True))
            self.topic_ui[key].set_visible(False)
        self.new_topic.set_visible(False)
        self.topic_ui['target'].connect('notify::selected', lambda *_: self.sync_options())

        self.scope = dropdown(['Copiar tudo', 'Quantidade', 'Entre links'])
        self.count, self.first, self.last = entry('Número de postagens'), entry('Link inicial'), entry('Link final')
        self.latest = Gtk.CheckButton(label='Mais recentes', active=True)
        self.after = entry('Retomar após ID (opcional)')
        self.pause = dropdown(['5 s', '10 s', '20 s', '30 s', '60 s'])
        self.silent = Gtk.CheckButton(label='Enviar sem notificar', active=True)
        self.scope.connect('notify::selected', lambda *_: self.sync_options())
        self.run_copy = button('Iniciar cópia', self.confirm_copy, True)
        self.stop_copy = button('Parar', self.service.stop)
        self.stop_copy.set_sensitive(False)
        self.filter_description = text('Sem remoções', 'muted')
        counters = stack(text('O que copiar?', 'title'), self.scope, self.count, self.latest, self.first, self.last,
                         self.after, text('Pausa entre lotes'), self.pause, self.silent,
                         button('Filtro de texto', self.configure_filter), self.filter_description,
                         text('Sem identificação de encaminhamento', 'muted'), self.run_copy, self.stop_copy, card=True)
        self.log = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        log_scroll = Gtk.ScrolledWindow(min_content_height=100, child=self.log)
        transfer = stack(header, routes, counters, stack(text('Atividade'), log_scroll, card=True))
        for position in ('top', 'bottom', 'start', 'end'):
            getattr(transfer, f'set_margin_{position}')(17)
        scroll = Gtk.ScrolledWindow(child=transfer)
        self.pages.add_named(scroll, 'copy')
        self.sync_options()

    def sync_options(self):
        mode = self.scope.get_selected()
        for control in (self.count, self.latest):
            control.set_visible(mode == 1)
        for control in (self.first, self.last):
            control.set_visible(mode == 2)
        labels = self.topic_names.get('target', [])
        index = self.topic_ui['target'].get_selected()
        self.new_topic.set_visible(self.topic_ui['target'].get_visible() and 0 <= index < len(labels)
                                   and labels[index][1] is None)

    def dialog(self, title, content, done=None, action='Continuar'):
        dialog = Gtk.Dialog(title=title, transient_for=self.window, modal=True)
        dialog.set_default_size(490, -1)
        dialog.get_content_area().append(content)
        for side in ('top', 'bottom', 'start', 'end'):
            getattr(content, f'set_margin_{side}')(15)
        dialog.add_button('Cancelar' if done else 'Fechar', Gtk.ResponseType.CANCEL)
        if done:
            dialog.add_button(action, Gtk.ResponseType.OK)
        dialog.connect('response', lambda dlg, response: (dlg.destroy(), done(response == Gtk.ResponseType.OK) if done else None))
        dialog.present()
        return dialog

    def configure(self, method=None):
        api, secret = entry('API ID'), entry('API Hash', True)
        tools = button('Abrir Development Tools', lambda: Gtk.show_uri(self.window, 'https://my.telegram.org/apps', 0))
        def save(accepted):
            if accepted:
                error = self.service.save(api.get_text(), secret.get_text())
                if error:
                    self.dialog('Configuração do aplicativo', text(error))
                elif method:
                    self.run(method)
        self.dialog('Configuração do aplicativo', stack(text('Use as credenciais do seu aplicativo do Telegram.'),
                    tools, api, secret), save, 'Salvar')

    def help(self):
        self.dialog('Tutorial', text('Em my.telegram.org, entre em Your Telegram Core e clique em Development Tools. '
                    'Informe seu API ID e API Hash. Entre por QR Code ou celular. Escolha a origem, o destino e '
                    'o alcance. Antes de copiar, confira a rota. O Telegram pode exigir uma pausa maior entre lotes.'))

    def enter(self, method):
        if json.loads(self.service.configuration())['configured']:
            self.run(method)
        else:
            self.configure(method)

    def choose(self, side):
        if self.busy:
            return
        field = Gtk.SearchEntry()
        listing = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        pairs = [(item, search_key(item['label'])) for item in self.rows]
        dialog = self.dialog('Buscar origem' if side == 'source' else 'Buscar destino',
                             stack(field, Gtk.ScrolledWindow(min_content_height=300, child=listing)))
        def set_chat(item):
            self.current[side] = item
            self.pick[side].set_label(item['label'])
            self.topic_ui[side].set_visible(item['forum'])
            self.topic_names[side] = []
            self.topic_ui[side].set_model(Gtk.StringList.new([]))
            self.sync_options()
            dialog.destroy()
            if item['forum']:
                self.run('topics', {'id': item['id'], 'side': side})
        def filter_rows(*_):
            while child := listing.get_first_child():
                listing.remove(child)
            query = search_key(field.get_text()).split()
            matches = [item for item, key in pairs if all(part in key for part in query)]
            for item in matches[:150]:
                listing.append(button(item['label'], lambda group=item: set_chat(group)))
            if len(matches) > 150:
                listing.append(text('Digite mais letras para refinar a busca.', 'muted'))
        field.connect('search-changed', filter_rows)
        filter_rows()

    def confirm_copy(self):
        if not all(self.current.values()):
            self.dialog('Escolha os grupos', text('Selecione origem e destino.'))
            return
        def get_topic(key):
            index = self.topic_ui[key].get_selected()
            topics = self.topic_names.get(key, [])
            return topics[index][1] if 0 <= index < len(topics) else None
        source, target = self.current['source'], self.current['target']
        job = dict(source=source['id'], target=target['id'], source_topic=get_topic('source'), target_topic=get_topic('target'),
                   new_topic=self.new_topic.get_text() if self.new_topic.get_visible() else '',
                   mode=('all', 'count', 'range')[self.scope.get_selected()], count=self.count.get_text(),
                   latest=self.latest.get_active(), first=self.first.get_text(), last=self.last.get_text(),
                   after=self.after.get_text(), pause=(5, 10, 20, 30, 60)[self.pause.get_selected()],
                   silent=self.silent.get_active(), filter_mode=self.filter_mode, filter_text=self.filter_text)
        summary = f"{source['label']} → {target['label']}"
        if self.filter_text.strip():
            summary += '\nFiltro de texto ativado.'
        self.dialog('Confirmar cópia', text(summary),
                    lambda ok: self.run('copy', job) if ok else None, 'Iniciar')

    def configure_filter(self):
        mode = dropdown(['Linhas que começam com', 'Trechos exatos'])
        mode.set_selected(0 if self.filter_mode == 'line' else 1)
        edit = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR)
        edit.get_buffer().set_text(self.filter_text)

        def save(accepted):
            if not accepted:
                return
            content = edit.get_buffer()
            value = content.get_text(content.get_start_iter(), content.get_end_iter(), False)
            selected = 'line' if mode.get_selected() == 0 else 'snippet'
            try:
                active = compile_rules(selected, value)
            except ValueError as error:
                self.dialog('Filtro de texto', text(str(error)))
                return
            self.filter_mode, self.filter_text = selected, value
            self.filter_description.set_text('Remoção ativada' if active else 'Sem remoções')

        self.dialog('Filtro de texto', stack(text('Uma regra por linha. Exemplo: Download Alternativo:'), mode,
                    Gtk.ScrolledWindow(min_content_height=120, child=edit)), save, 'Aplicar')

    def check_updates(self):
        self.run('update', {'platform': 'linux'})

    def show_updates(self, value):
        result = value['release']
        if result or value['error']:
            label = f"Atualização {result['version']} disponível." if result else 'Não foi possível consultar o GitHub.'
            url = result['url'] if result else RELEASES
            self.dialog('Verificar atualização', text(label),
                        lambda ok: Gtk.show_uri(self.window, url, 0) if ok else None, 'Abrir no navegador')
        else:
            self.dialog('Verificar atualização', text(f'O PeraGram {CURRENT} está atualizado para Linux.'))

    def run(self, method, data=None):
        if not self.service.start(method, json.dumps(data or {})):
            return
        self.busy = True
        self.method = method
        self.status.set_text('Conectando ao Telegram…')
        self.controls()

    def controls(self):
        for item in (*self.connect_buttons, *self.pick.values(), self.refresh, self.run_copy):
            item.set_sensitive(not self.busy)
        self.stop_copy.set_sensitive(self.busy and self.method == 'copy')

    def on_close(self, *_):
        self.service.stop()
        return False

    def render_qr(self, rows):
        if rows is None:
            if self.qr:
                self.qr.destroy()
                self.qr = None
            return
        if not self.qr:
            self.qr_area = Gtk.DrawingArea(content_width=285, content_height=285)
            self.qr = self.dialog('Entrar com QR Code', stack(text('Telegram → Configurações → Dispositivos → Conectar dispositivo'),
                                                                   self.qr_area))
            self.qr.connect('response', lambda *_: self.service.stop())
        def draw(_, context, width, height, data=None):
            context.set_source_rgb(1, 1, 1)
            context.paint()
            if rows:
                step = max(1, min(width, height) // len(rows))
                dx, dy = (width-step*len(rows))//2, (height-step*len(rows))//2
                context.set_source_rgb(0, 0, 0)
                for y, row in enumerate(rows):
                    for x, color in enumerate(row):
                        if color:
                            context.rectangle(dx+x*step, dy+y*step, step, step)
                context.fill()
        self.qr_area.set_draw_func(draw)
        self.qr_area.queue_draw()

    def poll(self):
        for event in json.loads(self.service.drain()):
            kind, value = event['kind'], event['value']
            if kind in ('error', 'log'):
                self.status.set_text(value)
                buffer = self.log.get_buffer()
                buffer.insert(buffer.get_end_iter(), value + '\n')
                if kind == 'error':
                    self.dialog('PeraGram', text(value))
            elif kind == 'chats':
                self.rows = value['items']
                self.account.set_text(f"Transferir mensagens · {value['name']}")
                self.pages.set_visible_child_name('copy')
            elif kind == 'login':
                self.pages.set_visible_child_name('login')
                self.status.set_text('Escolha como entrar no Telegram.')
            elif kind == 'topics':
                side = value['side']
                topics = list(value['items'].items())
                if side == 'target':
                    topics.append(('Criar novo tópico…', None))
                self.topic_names[side] = topics
                self.topic_ui[side].set_model(Gtk.StringList.new([name for name, _ in topics]))
                self.sync_options()
            elif kind == 'prompt':
                field = entry(value['text'], value['secret'])
                self.dialog(value['title'], stack(text(value['text']), field),
                            lambda ok, control=field: self.service.respond(control.get_text() if ok else None))
            elif kind == 'qr':
                self.render_qr(value)
            elif kind == 'update':
                self.show_updates(value)
            elif kind == 'done':
                self.busy = False
                self.controls()
        return GLib.SOURCE_CONTINUE


if __name__ == '__main__':
    app = PeraGram()
    if '--smoke' in sys.argv:
        app.connect('activate', lambda *_: GLib.timeout_add(500, app.quit))
    app.run([sys.argv[0]])
