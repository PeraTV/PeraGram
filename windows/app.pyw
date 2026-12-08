import asyncio
import queue
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, ttk

from pera_ui import (BG, CYAN, INK, INSET, LIME, LINE, MUTED, SURFACE, Chrome, Dialogs, Panel,
                     Workspace, brand, enable_windows_dpi, install_theme, pixels, popup, present_modal, work_area)
from telegram_core import (Cancelled, Telegram, data_dir, deployment_credentials, load_credentials, parse_credentials,
                           parse_post_link, prepare_dependency, route_labels, save_credentials, search_key)
from release_updates import CURRENT, RELEASES, check_release
from text_filter import compile_rules


messagebox = simpledialog = Dialogs()
CORE_APPS = 'https://my.telegram.org/apps'
CHOOSE_GROUP = 'Buscar grupo ou canal'
NEW_TOPIC = 'Criar um tópico novo…'
GUIDE = (
    ('Conecte sua conta', 'Escolha QR Code ou Celular na tela inicial. Para QR Code, abra o '
     'Telegram no celular e vá em Configurações → Dispositivos → Conectar dispositivo. Para telefone, '
     'digite seu número com DDI e o código recebido. Se solicitado, informe a senha da verificação '
     'em duas etapas. A sessão fica salva neste dispositivo.'),
    ('Escolha o grupo de origem', 'Abra Buscar grupo ou canal e digite o nome do grupo. A conta deve ter acesso ao '
     'histórico. O programa detecta se o grupo tem tópicos. Em um grupo com tópicos, escolha o '
     'tópico a copiar. O ID entre colchetes ajuda a distinguir nomes iguais.'),
    ('Configure o destino', 'Escolha o grupo que vai receber as mensagens. Sua conta precisa poder '
     'publicar nele. Em um grupo com tópicos, selecione um tópico existente ou use Criar um tópico novo '
     'se tiver permissão. Para copiar vários tópicos separadamente, repita a operação para cada um.'),
    ('Escolha o que copiar', 'Use Copiar tudo, Quantidade ou Entre links. Em Quantidade, escolha se quer as '
     'postagens mais recentes ou mais antigas. Um álbum vale uma postagem. Em Entre links, cole os links da '
     'primeira e da última postagem da origem. Ambas são incluídas. Para testar, selecione um destino de teste '
     'e uma quantidade pequena. A cópia segue da mais antiga para a mais recente. O envio oculta a indicação de '
     'encaminhamento e respeita o bloqueio do Telegram. Mensagens de serviço e vínculos de respostas ficam fora da cópia.'),
    ('Pare e retome', 'Parar encerra a operação entre requisições. Se houve erro durante um envio, '
     'confira o último lote no destino. Para retomar, use o mesmo caminho e informe em Após o ID '
     'o último ID de origem já copiado. O histórico de progresso indica o último ID confirmado.'),
    ('Remova linhas ou trechos', 'Em Filtro de texto, digite uma regra por linha. Use Linhas que começam com '
     'para apagar um rótulo e o que vem na mesma linha. Use Trechos exatos para remover só o que digitou. '
     'O filtro atua no texto e nas legendas da nova cópia.'),
)


def label(parent, value, *, bg=SURFACE, size=10, bold=False, color=INK):
    return tk.Label(parent, text=value, bg=bg, fg=color, anchor='w', justify='left',
                    font=('Segoe UI', size, 'bold' if bold else 'normal'))



class ChatCard:
    def __init__(self, parent, title, target, on_search, on_topics):
        self.target = target
        self.frame = Panel(parent, padding=(17, 14))
        inner = self.frame.body
        label(inner, title, size=13, bold=True, color=CYAN if target else LIME).pack(anchor='w', pady=(0, 8))
        self.chat = tk.StringVar(value=CHOOSE_GROUP)
        self.search = ttk.Button(inner, width=25, text=f'⌕   {CHOOSE_GROUP}',
                                 style='Group.TButton', command=lambda: on_search(self))
        self.search.pack(fill='x')
        self.chat.trace_add('write', self.update_caption)
        self.forum = tk.BooleanVar(value=False)
        modes = tk.Frame(inner, bg=SURFACE)
        modes.pack(fill='x', pady=(8, 0))
        self.modes = []
        for caption, value in [('Com tópicos', True), ('Sem tópicos', False)]:
            button = ttk.Radiobutton(modes, text=caption, value=value, variable=self.forum,
                                     style='Segment.TRadiobutton', command=lambda: on_topics(self))
            button.pack(side='left', padx=(0, 4))
            self.modes.append(button)
        self.topic_row = tk.Frame(inner, bg=SURFACE)
        label(self.topic_row, 'Tópico', color=MUTED).pack(side='left', padx=(0, 8))
        self.topic = ttk.Combobox(self.topic_row, state='readonly', width=12)
        self.topic.pack(side='left', fill='x', expand=True)
        self.reload = ttk.Button(self.topic_row, text='Atualizar', command=lambda: on_topics(self))
        self.reload.pack(side='right', padx=(5, 0))
        self.topics = {}
        self.populate(False)

    def update_caption(self, *_):
        name = self.chat.get().rsplit('  [', 1)[0]
        caption = name if len(name) <= 34 else name[:33] + '…'
        self.search.configure(text=f'⌕   {caption}')

    def set_mode(self, forum):
        self.forum.set(forum)
        if forum:
            self.topic_row.pack(fill='x', pady=(8, 0))
        else:
            self.topic_row.pack_forget()
        self.topics = {}
        self.topic.configure(values=())
        self.topic.set('Selecione um tópico' if forum else '')

    def populate(self, enabled):
        self.search.state(['!disabled'] if enabled else ['disabled'])
        for button in self.modes:
            button.state(['!disabled'] if enabled else ['disabled'])
        self.topic.configure(state='readonly' if enabled else 'disabled')
        self.reload.state(['!disabled'] if enabled else ['disabled'])

    def set_topics(self, topics):
        previous = self.topic.get()
        self.topics = topics
        choices = tuple(topics) + ((NEW_TOPIC,) if self.target else ())
        self.topic.configure(values=choices)
        self.topic.set(previous if previous in choices else 'Selecione um tópico')


class App:
    def __init__(self, root):
        self.root = root
        self.chats = {}
        self.preconfigured = deployment_credentials()
        self.credentials = self.preconfigured or load_credentials()
        self.events = queue.Queue()
        self.stop = threading.Event()
        self.busy = False
        self.close_after_work = False
        self.guide_window = None
        self.qr_window = None
        self.filter_mode = 'line'
        self.filter_text = ''
        self.checking_update = False
        self.build()
        self.show_login()
        root.protocol('WM_DELETE_WINDOW', self.close)
        root.after(75, self.poll)
        if self.credentials and (data_dir() / 'conta.session').is_file():
            root.after(250, self.refresh_groups)

    def build(self):
        root = self.root
        x, y, available_width, available_height = work_area(root)
        width, height = min(pixels(root, 1190), available_width), min(pixels(root, 785), available_height)
        root.geometry(f'{width}x{height}{x+(available_width-width)//2:+d}{y+(available_height-height)//2:+d}')
        root.minsize(min(pixels(root, 905), available_width), min(pixels(root, 640), available_height))
        root.configure(bg=BG)
        install_theme(root)
        self.chrome = Chrome(root, 'PeraGram', self.close, main=True)
        self.status = tk.StringVar(value='')
        self.account = tk.StringVar(value='Aguardando conexão')
        icon_path = Path(__file__).with_name('peragram.ico')
        if icon_path.is_file():
            root.iconbitmap(str(icon_path))
        self.build_login()
        shell = self.copy_page = tk.Frame(self.chrome.body, bg=BG, padx=16, pady=13)
        rail = Panel(shell, color=INSET, padding=(14, 15))
        rail.pack(side='left', fill='y', padx=(0, 13))
        brand(rail.body, 48).pack(anchor='w')
        label(rail.body, 'PeraGram', bg=INSET, size=17, bold=True).pack(anchor='w', pady=(5, 18))
        nav = Panel(rail.body, color='#263921', border='#455a32', padding=(10, 8), radius=13)
        nav.pack(fill='x', pady=(0, 7))
        label(nav.body, 'Transferência', bg='#263921', color=LIME, bold=True).pack(anchor='w')
        self.connect_button = ttk.Button(rail.body, text='Atualizar grupos', command=self.refresh_groups)
        self.connect_button.pack(fill='x', pady=4)
        ttk.Button(rail.body, text='Tutorial', command=self.show_guide).pack(fill='x', pady=4)
        ttk.Button(rail.body, text='Verificar atualização', command=self.check_updates).pack(fill='x', pady=4)
        account = label(rail.body, '', bg=INSET, color=MUTED)
        account.configure(textvariable=self.account, wraplength=130)
        account.pack(side='bottom', fill='x', pady=(9, 2))
        layout = Workspace(shell)
        layout.pack(side='left', fill='both', expand=True)
        workspace = layout.body
        header = tk.Frame(workspace, bg=BG)
        header.pack(fill='x', pady=(0, 11))
        label(header, 'Transferir mensagens', bg=BG, size=21, bold=True).pack(anchor='w')

        route = tk.Frame(workspace, bg=BG)
        route.pack(fill='x', pady=(0, 12))
        route.columnconfigure(0, weight=1, uniform='chat')
        route.columnconfigure(2, weight=1, uniform='chat')
        self.source = ChatCard(route, 'Origem', False, self.search_chat, self.load_topics)
        self.target = ChatCard(route, 'Destino', True, self.search_chat, self.load_topics)
        self.source.frame.grid(row=0, column=0, sticky='nsew')
        label(route, '→', bg=BG, color=CYAN, size=18).grid(row=0, column=1, padx=10)
        self.target.frame.grid(row=0, column=2, sticky='nsew')
        self.build_scope(workspace)
        actions = tk.Frame(workspace, bg=BG)
        actions.pack(fill='x', pady=(0, 10))
        self.start_button = ttk.Button(actions, text='Iniciar cópia', style='Accent.TButton', command=self.start_copy)
        self.start_button.pack(side='left')
        self.start_button.state(['disabled'])
        self.stop_button = ttk.Button(actions, text='Parar', command=self.request_stop)
        self.stop_button.pack(side='left', padx=7)
        self.stop_button.state(['disabled'])
        label(actions, '✓  Sem “Encaminhado de”', bg=BG, color=LIME, bold=True).pack(side='right')
        activity = Panel(workspace, padding=(14, 10))
        activity.pack(fill='both', expand=True)
        log_box = activity.body
        label(log_box, 'Atividade', size=12, bold=True, color=CYAN).pack(fill='x')
        status = label(log_box, '', bold=True, color=MUTED)
        status.configure(textvariable=self.status, wraplength=680)
        status.pack(fill='x', pady=(3, 7))
        scroll = ttk.Scrollbar(log_box)
        scroll.pack(side='right', fill='y')
        self.log = tk.Text(log_box, height=2, wrap='word', relief='flat', bg=INSET, fg=MUTED,
                           font=('Consolas', 10), padx=9, pady=6, state='disabled',
                           yscrollcommand=scroll.set, highlightthickness=0)
        self.log.pack(fill='both', expand=True)
        scroll.configure(command=self.log.yview)

    def build_scope(self, parent):
        scope_panel = Panel(parent, padding=(16, 11))
        scope_panel.pack(fill='x', pady=(0, 10))
        settings = scope_panel.body
        label(settings, 'O que copiar?', size=13, bold=True).pack(anchor='w', pady=(0, 7))
        choices = tk.Frame(settings, bg=SURFACE)
        choices.pack(fill='x')
        self.scope = tk.StringVar(value='all')
        for title, mode in (('Copiar tudo', 'all'), ('Quantidade', 'count'), ('Entre links', 'range')):
            ttk.Radiobutton(choices, text=title, value=mode, variable=self.scope, style='Segment.TRadiobutton',
                            command=self.update_scope).pack(side='left', padx=(0, 6))

        self.scope_details = tk.Frame(settings, bg=SURFACE)
        self.scope_details.pack(fill='x', pady=(9, 4))
        self.all_note = label(self.scope_details, 'Todo o histórico disponível na origem selecionada.', color=MUTED)
        self.count_row = tk.Frame(self.scope_details, bg=SURFACE)
        label(self.count_row, 'Postagens', color=MUTED).pack(side='left', padx=(0, 6))
        self.limit = ttk.Entry(self.count_row, width=8)
        self.limit.pack(side='left', padx=(0, 9))
        self.order = ttk.Combobox(self.count_row, values=('Mais recentes', 'Mais antigas'), state='readonly', width=15)
        self.order.set('Mais recentes')
        self.order.pack(side='left', padx=(0, 10))
        label(self.count_row, 'Um álbum conta como uma postagem.', color=MUTED).pack(side='left')
        self.range_row = tk.Frame(self.scope_details, bg=SURFACE)
        self.range_row.columnconfigure((0, 1), weight=1, uniform='links')
        for index, title in enumerate(('Link inicial', 'Link final')):
            label(self.range_row, title, color=MUTED).grid(row=0, column=index, sticky='w', padx=(0, 9))
            entry = ttk.Entry(self.range_row, width=22)
            entry.grid(row=1, column=index, sticky='ew', pady=(4, 0), padx=(0, 9))
            if index == 0:
                self.first_link = entry
            else:
                self.last_link = entry
        footer = tk.Frame(settings, bg=SURFACE)
        footer.pack(fill='x', pady=(5, 0))
        self.silent = tk.BooleanVar(value=True)
        ttk.Checkbutton(footer, text='Enviar sem notificar', variable=self.silent).pack(side='left')
        self.after_id = ttk.Entry(footer, width=10)
        self.after_id.pack(side='right')
        label(footer, 'Retomar após ID', color=MUTED).pack(side='right', padx=7)
        label(footer, 'Pausa entre lotes', color=MUTED).pack(side='left', padx=(10, 4))
        self.pause = ttk.Combobox(footer, values=('5 s', '10 s', '20 s', '30 s', '60 s'), state='readonly', width=5)
        self.pause.set('5 s')
        self.pause.pack(side='left')
        filter_bar = tk.Frame(settings, bg=SURFACE)
        filter_bar.pack(fill='x', pady=(5, 0))
        ttk.Button(filter_bar, text='Filtro de texto', command=self.configure_filter).pack(side='left')
        self.filter_summary = tk.StringVar(value='Sem remoções')
        summary = label(filter_bar, '', color=MUTED)
        summary.configure(textvariable=self.filter_summary)
        summary.pack(side='left', padx=9)
        self.update_scope()

    def update_scope(self):
        for pane in (self.all_note, self.count_row, self.range_row):
            pane.pack_forget()
        panes = {'all': self.all_note, 'count': self.count_row, 'range': self.range_row}
        panes[self.scope.get()].pack(fill='x')

    def build_login(self):
        page = self.login_page = tk.Frame(self.chrome.body, bg=BG, padx=22, pady=18)
        panes = tk.Frame(page, bg=BG)
        panes.place(relx=0.5, rely=0.5, anchor='center', relwidth=0.93, relheight=0.81)
        panes.columnconfigure(0, weight=1, uniform='signin')
        panes.columnconfigure(1, weight=1, uniform='signin')
        panes.rowconfigure(0, weight=1)
        hero = Panel(panes, color='#101c22', border='#304d43', padding=(21, 20), radius=34)
        hero.grid(row=0, column=0, sticky='nsew', padx=(0, 10))
        art = tk.Label(hero.body, bg='#101c22', borderwidth=0, highlightthickness=0)
        art._backdrop = tk.PhotoImage(master=art, file=str(Path(__file__).with_name('assets') / 'hero.png'))
        art.configure(image=art._backdrop)
        art.place(relx=0.5, rely=0.46, anchor='center')
        brand(hero.body, size=145).place(relx=0.5, rely=0.40, anchor='center')
        label(hero.body, 'PeraGram', bg='#101c22', size=29, bold=True).place(relx=0.5, rely=0.73, anchor='center')
        label(hero.body, 'Copie mensagens entre grupos do Telegram', bg='#101c22', color=MUTED).place(
            relx=0.5, rely=0.85, anchor='center')
        panel = Panel(panes, padding=(25, 21), radius=34)
        panel.grid(row=0, column=1, sticky='nsew', padx=(10, 0))
        card = panel.body
        label(card, 'Entrar no Telegram', size=20, bold=True).pack(anchor='w', pady=(5, 17))
        self.login_buttons = []
        for method, title, detail in (
            ('qr', 'Entrar com QR Code', 'Escaneie com o Telegram aberto no celular.'),
            ('phone', 'Entrar com celular', 'Receba o código do Telegram no seu número.'),
        ):
            button = ttk.Button(card, text=title, style='Accent.TButton' if method == 'qr' else 'TButton',
                                command=lambda value=method: self.connect(value))
            button.pack(fill='x')
            self.login_buttons.append(button)
            label(card, detail, color=MUTED).pack(anchor='w', pady=(4, 12))
        status = label(card, '', color=MUTED)
        status.configure(textvariable=self.status, wraplength=420)
        status.pack(fill='x', pady=(0, 8))
        tools = tk.Frame(card, bg=SURFACE)
        tools.pack(fill='x')
        ttk.Button(tools, text='Tutorial', command=self.show_guide).pack(side='left')
        if not self.preconfigured:
            setup = ttk.Button(tools, text='Configuração do aplicativo', command=self.show_setup)
            setup.pack(side='right')
            self.login_buttons.append(setup)
        ttk.Button(card, text='Verificar atualização', command=self.check_updates).pack(anchor='w', pady=(5, 0))

    def configure_filter(self):
        window, base = popup(self.root, 'Filtro de texto', width=630, height=430)
        panel = Panel(base, padding=(16, 12))
        panel.pack(fill='both', expand=True, padx=10, pady=10)
        content = panel.body
        label(content, 'Uma regra por linha', size=15, bold=True).pack(anchor='w')
        label(content, 'Exemplo: Download Alternativo:', color=MUTED).pack(anchor='w', pady=(4, 8))
        mode = ttk.Combobox(content, state='readonly', values=('Linhas que começam com', 'Trechos exatos'))
        mode.current(0 if self.filter_mode == 'line' else 1)
        mode.pack(fill='x', pady=(0, 8))
        edit = tk.Text(content, height=5, wrap='word', bg=INSET, fg=INK, insertbackground=INK,
                       padx=7, pady=5, relief='flat', highlightthickness=0)
        edit.insert('1.0', self.filter_text)
        edit.pack(fill='both', expand=True)

        def save():
            rule = 'line' if mode.current() == 0 else 'snippet'
            value = edit.get('1.0', 'end-1c')
            try:
                active = compile_rules(rule, value)
            except ValueError as error:
                messagebox.showwarning('Filtro de texto', str(error), parent=window)
                return
            self.filter_mode, self.filter_text = rule, value
            self.filter_summary.set('Remoção ativada' if active else 'Sem remoções')
            window.destroy()

        footer = tk.Frame(content, bg=SURFACE)
        footer.pack(fill='x', pady=(8, 0))
        ttk.Button(footer, text='Limpar regras', command=lambda: edit.delete('1.0', 'end')).pack(side='left')
        ttk.Button(footer, style='Accent.TButton', text='Aplicar filtro', command=save).pack(side='right')
        present_modal(window, edit)

    def check_updates(self):
        if self.checking_update:
            return
        self.checking_update = True
        self.status.set('Verificando atualização no GitHub…')

        def worker():
            try:
                self.events.put(('update', (check_release('windows'), False)))
            except Exception:
                self.events.put(('update', (None, True)))

        threading.Thread(target=worker, daemon=True).start()

    def show_updates(self, result, failed):
        self.checking_update = False
        if result:
            self.status.set(f"Atualização {result['version']} disponível.")
            if messagebox.askyesno('Atualização disponível', 'Abrir o download da nova versão?', parent=self.root):
                webbrowser.open(result['url'])
        elif failed:
            self.status.set('Não foi possível consultar o GitHub.')
            if messagebox.askyesno('Verificar atualização', 'Abrir a página de versões do PeraGram?', parent=self.root):
                webbrowser.open(RELEASES)
        else:
            info = f'O PeraGram {CURRENT} já é a versão mais recente disponível para Windows.'
            self.status.set(info)
            messagebox.showinfo('Verificar atualização', info, parent=self.root)

    def show_login(self):
        self.copy_page.pack_forget()
        self.login_page.pack(fill='both', expand=True)

    def show_copy(self):
        self.login_page.pack_forget()
        self.copy_page.pack(fill='both', expand=True)

    def show_setup(self, login_method=None):
        window, base = popup(self.root, 'Configuração do aplicativo', width=655, height=355)
        panel = Panel(base, padding=(17, 13))
        panel.pack(fill='both', expand=True, padx=10, pady=10)
        content = panel.body
        explanation = ('Este PC ainda não tem as credenciais do PeraGram. Preencha uma vez. '
                       'Ao salvar, o programa abre o login que você escolheu.' if login_method else
                       'Preencha uma vez com as credenciais do PeraGram. Para distribuir o programa '
                       'com login direto, salve o arquivo de configuração ao lado do inicializador.')
        description = label(content, explanation, color=MUTED)
        description.configure(wraplength=565)
        description.pack(fill='x', pady=(0, 12))
        label(content, 'API ID', bold=True).pack(anchor='w')
        api_id = ttk.Entry(content, width=46)
        api_id.pack(fill='x', pady=(2, 8))
        label(content, 'API Hash', bold=True).pack(anchor='w')
        api_hash = ttk.Entry(content, width=46, show='•')
        api_hash.pack(fill='x', pady=(2, 10))
        if self.credentials:
            api_id.insert(0, str(self.credentials[0]))
            api_hash.insert(0, self.credentials[1])

        def save(export=False):
            try:
                credentials = parse_credentials(api_id.get().strip(), api_hash.get().strip())
                if export:
                    folder = filedialog.askdirectory(parent=window, title='Pasta do inicializador')
                    if not folder:
                        return
                    destination = Path(folder) / 'telegram-app.json'
                    if destination.exists() and not messagebox.askyesno('Substituir configuração?',
                            'Já existe um telegram-app.json nessa pasta. Substituir?', parent=window):
                        return
                    save_credentials(credentials, destination)
                    messagebox.showinfo('Configuração salva', f'Arquivo criado em {destination}', parent=window)
                else:
                    save_credentials(credentials)
                    self.credentials = credentials
                    self.status.set('Configuração salva. Escolha como entrar.')
                    window.destroy()
                    if login_method:
                        self.connect(login_method)
            except (OSError, ValueError) as error:
                messagebox.showerror('Configuração do aplicativo', str(error), parent=window)

        body = tk.Frame(content, bg=SURFACE)
        body.pack(fill='x', pady=(3, 0))
        ttk.Button(body, text='Onde encontrar as chaves', command=lambda: self.show_core_guide(window)).pack(side='left')
        ttk.Button(body, text='Exportar configuração', command=lambda: save(True)).pack(side='left', padx=5)
        save_label = 'Salvar e entrar' if login_method else 'Salvar neste PC'
        ttk.Button(body, text=save_label, style='Accent.TButton', command=save).pack(side='right')
        window.bind('<Escape>', lambda _: window.destroy())
        present_modal(window, api_id)

    def show_core_guide(self, parent):
        window, base = popup(parent, 'Onde encontrar API ID e API Hash', width=655, height=409)
        panel = Panel(base, padding=(19, 14))
        panel.pack(fill='both', expand=True, padx=10, pady=10)
        content = panel.body
        label(content, 'Your Telegram Core', size=18, bold=True).pack(anchor='w')
        intro = label(content, 'Depois de entrar em my.telegram.org, clique no cartão Development Tools, à esquerda.',
                      color=MUTED)
        intro.configure(wraplength=570)
        intro.pack(anchor='w', pady=(5, 12))
        layout = tk.Frame(content, bg=SURFACE)
        layout.pack(fill='x', pady=(0, 11))
        layout.columnconfigure(0, weight=2)
        layout.columnconfigure(1, weight=1)
        selected = Panel(layout, color='#263921', border=LIME, padding=(12, 11), radius=14)
        selected.grid(row=0, column=0, rowspan=2, sticky='nsew', padx=(0, 7))
        label(selected.body, 'Development Tools', bg='#263921', size=12, bold=True).pack(anchor='w')
        label(selected.body, 'É aqui que você clica', bg='#263921', color=LIME).pack(anchor='w', pady=(6, 0))
        for row, title in enumerate(('Delete account', 'Log out')):
            option = label(layout, title, bg=BG, color=MUTED)
            option.configure(padx=9, pady=7)
            option.grid(row=row, column=1, sticky='nsew', pady=(0, 3))
        instructions = label(content, 'Abra o aplicativo já cadastrado ou crie um. Na página do aplicativo, copie '
                             'App api_id e App api_hash e volte ao PeraGram.', color=MUTED)
        instructions.configure(wraplength=570)
        instructions.pack(anchor='w', pady=(0, 10))
        ttk.Button(content, text='Abrir Development Tools', style='Accent.TButton',
                   command=lambda: webbrowser.open(CORE_APPS)).pack(anchor='w')
        previous_grab = parent.grab_current()
        present_modal(window)
        parent.wait_window(window)
        if previous_grab and previous_grab.winfo_exists():
            previous_grab.grab_set()

    def show_guide(self):
        if self.guide_window and self.guide_window.winfo_exists():
            self.guide_window.lift()
            return
        window, base = popup(self.root, 'Tutorial do PeraGram', width=710, height=580)
        self.guide_window = window
        panel = Panel(base, padding=(14, 12))
        panel.pack(fill='both', expand=True, padx=10, pady=10)
        ttk.Button(panel.body, text='Onde encontrar API ID e API Hash', command=lambda: self.show_core_guide(window)).pack(
            anchor='w', pady=(0, 8))
        scroll = ttk.Scrollbar(panel.body)
        scroll.pack(side='right', fill='y')
        guide = tk.Text(panel.body, wrap='word', relief='flat', padx=13, pady=10, bg=INSET, fg=INK,
                        font=('Segoe UI', 11), yscrollcommand=scroll.set)
        guide.pack(fill='both', expand=True)
        scroll.configure(command=guide.yview)
        guide.tag_configure('title', font=('Segoe UI', 12, 'bold'), foreground=CYAN)
        for index, (title, body) in enumerate(GUIDE, 1):
            guide.insert('end', f'{index}. {title}\n', 'title')
            guide.insert('end', body + '\n\n')
        guide.configure(state='disabled')

    def connect(self, method):
        if self.busy:
            return
        credentials = self.credentials
        if not credentials:
            self.status.set('Este pacote precisa da configuração inicial do aplicativo.')
            self.show_setup(method)
            return

        async def action(telegram):
            name = await telegram.login(lambda: method,
                                        lambda rows: self.events.put(('qr', rows)))
            return name, await telegram.chats()

        status = ('Conectando para gerar o QR Code…' if method == 'qr' else
                  'Conectando para solicitar seu telefone…')
        self.run(status, action, self.groups_ready, receive_updates=(method == 'qr'))

    def refresh_groups(self):
        if self.busy or not self.credentials:
            return

        async def action(telegram):
            me = await telegram.client.get_me()
            if me is None or me.bot:
                return None
            return me.first_name or me.username or 'Telegram', await telegram.chats()

        self.run('Carregando grupos…', action, self.groups_ready)

    def groups_ready(self, result):
        previous = self.chats
        if result is None:
            self.chats = {}
            self.show_login()
            self.status.set('Escolha como entrar no Telegram.')
        else:
            name, self.chats = result
            self.show_copy()
            self.account.set(name)
            self.status.set(f'Conectado como {name}. Grupos e canais carregados: {len(self.chats)}.')
        for card in (self.source, self.target):
            chat = card.chat.get()
            if chat not in self.chats or self.chats[chat] != previous.get(chat):
                card.chat.set(CHOOSE_GROUP)
                card.set_mode(False)

    def display_qr(self, rows):
        if rows is None:
            if self.qr_window:
                self.qr_window.destroy()
                self.qr_window = None
            return
        if self.close_after_work or self.stop.is_set():
            return
        if self.qr_window is None:
            window, base = popup(self.root, 'Entrar com QR Code', width=475, height=520, close=self.cancel_qr)
            self.qr_window = window
            panel = Panel(base, padding=(18, 13))
            panel.pack(fill='both', expand=True, padx=10, pady=10)
            content = panel.body
            label(content, 'Escaneie no Telegram', size=16, bold=True).pack(anchor='w')
            label(content, 'No celular, abra Configurações → Dispositivos.\nToque em Conectar dispositivo e aponte a câmera.',
                  color=MUTED).pack(anchor='w', pady=(6, 12))
            self.qr_image = tk.Label(content, bg=SURFACE, fg=MUTED)
            self.qr_image.pack(pady=(0, 10))
            ttk.Button(content, text='Cancelar', command=self.cancel_qr).pack(anchor='e')
            window.protocol('WM_DELETE_WINDOW', self.cancel_qr)
            window.bind('<Escape>', lambda _: self.cancel_qr())
            present_modal(window)
        if not rows:
            self.qr_image.configure(image='', text='Atualizando QR Code…')
            return
        image = tk.PhotoImage(master=self.qr_window, width=len(rows), height=len(rows))
        colors = ' '.join('{' + ' '.join('#000000' if pixel else '#ffffff' for pixel in row) + '}'
                          for row in rows)
        image.put(colors)
        scale = max(1, pixels(self.qr_window, 280) // len(rows))
        self.qr_bitmap = image.zoom(scale, scale)
        self.qr_image.configure(image=self.qr_bitmap, text='')

    def cancel_qr(self):
        self.request_stop()
        self.display_qr(None)

    def request_ui(self, event, *details):
        answer = queue.Queue(maxsize=1)
        self.events.put((event, (details, answer)))
        return answer.get()

    def search_chat(self, card):
        if self.busy or not self.chats:
            return
        window, base = popup(self.root, 'Buscar destino' if card.target else 'Buscar origem', width=610, height=510)
        panel = Panel(base, padding=(15, 12))
        panel.pack(fill='both', expand=True, padx=10, pady=10)
        content = panel.body
        label(content, 'Buscar por nome do grupo ou canal', size=14, bold=True).pack(anchor='w', pady=(0, 7))
        query = tk.StringVar(master=window)
        field = ttk.Entry(content, textvariable=query)
        field.pack(fill='x', pady=(0, 8))
        results = Panel(content, color=INSET, padding=(5, 5), radius=12)
        results.pack(fill='both', expand=True)
        matches = results.body
        scroll = ttk.Scrollbar(matches)
        scroll.pack(side='right', fill='y')
        items = tk.Variable(master=window)
        listing = tk.Listbox(matches, bg=INSET, fg=INK, selectbackground='#283c38', selectforeground=LIME,
                             relief='flat', highlightthickness=0, activestyle='none',
                             exportselection=False, yscrollcommand=scroll.set, listvariable=items, font=('Segoe UI', 11))
        listing.pack(fill='both', expand=True, padx=4, pady=4)
        scroll.configure(command=listing.yview)
        footer = tk.Frame(content, bg=SURFACE)
        footer.pack(fill='x', pady=(9, 0))
        found = tk.StringVar()
        summary = label(footer, '', color=MUTED)
        summary.configure(textvariable=found)
        summary.pack(side='left')
        choices = []
        indexed = [(name, search_key(name)) for name in self.chats]
        pending = None

        def select(_=None):
            if pending:
                window.after_cancel(pending)
                filter_names()
            selection = listing.curselection()
            if selection:
                name = choices[selection[0]]
                window.destroy()
                if name != card.chat.get():
                    card.chat.set(name)
                    self.choose_chat(card)
            return 'break'

        button = ttk.Button(footer, text='Selecionar', style='Accent.TButton', command=select)
        button.pack(side='right')

        def filter_names():
            nonlocal pending
            pending = None
            words = search_key(query.get()).split()
            choices[:] = [name for name, key in indexed if all(word in key for word in words)]
            items.set(tuple(choices))
            listing.selection_clear(0, 'end')
            found.set(f'{len(choices)} resultados' if choices else 'Nenhum grupo encontrado')
            button.state(['!disabled'] if choices else ['disabled'])
            if choices:
                current = choices.index(card.chat.get()) if card.chat.get() in choices else 0
                listing.selection_set(current)
                listing.activate(current)
                listing.see(current)

        def schedule_filter(*_):
            nonlocal pending
            if pending:
                window.after_cancel(pending)
            pending = window.after(85, filter_names)

        def focus_results(_):
            if choices:
                listing.focus_set()
            return 'break'

        listing.bind('<Double-1>', select)
        listing.bind('<Return>', select)
        field.bind('<Return>', select)
        field.bind('<Down>', focus_results)
        window.bind('<Escape>', lambda _: window.destroy())
        query.trace_add('write', schedule_filter)
        window.bind('<Destroy>', lambda event: window.after_cancel(pending) if event.widget is window and pending else None)
        filter_names()
        present_modal(window, field)

    def choose_chat(self, card):
        if selected := self.chats.get(card.chat.get()):
            card.set_mode(selected[1])
            if selected[1]:
                self.load_topics(card)

    def load_topics(self, card):
        if self.busy:
            return
        selected = self.chats.get(card.chat.get())
        if not selected:
            card.set_mode(False)
            return
        if card.forum.get() != selected[1]:
            card.set_mode(selected[1])
            mode = 'com tópicos' if selected[1] else 'sem tópicos'
            self.status.set(f'O grupo selecionado está configurado {mode} no Telegram.')
            if not selected[1] or card.topics:
                return
        if not card.forum.get():
            card.set_mode(False)
            return

        def ready(topics):
            card.set_topics(topics)
            self.status.set(f'Tópicos carregados: {len(topics)}.')

        self.run('Carregando tópicos…', lambda telegram: telegram.topics(selected[0]), ready)

    def start_copy(self):
        source_name, target_name = self.source.chat.get(), self.target.chat.get()
        if source_name not in self.chats or target_name not in self.chats:
            messagebox.showwarning('Selecione os grupos', 'Escolha a origem e o destino.', parent=self.root)
            return
        source_topic, target_topic = self.source.topic.get(), self.target.topic.get()
        if ((self.source.forum.get() and source_topic not in self.source.topics) or
                (self.target.forum.get() and target_topic not in (*self.target.topics, NEW_TOPIC))):
            messagebox.showwarning('Selecione os tópicos', 'Escolha um tópico para cada grupo com tópicos.', parent=self.root)
            return
        source_id, source_forum = self.chats[source_name]
        target_id, target_forum = self.chats[target_name]
        source_topic_id = self.source.topics.get(source_topic)
        target_topic_id = self.target.topics.get(target_topic)
        if source_id == target_id and source_topic_id == target_topic_id and target_topic != NEW_TOPIC:
            messagebox.showwarning('Mesmo destino', 'Escolha um grupo ou tópico diferente da origem.', parent=self.root)
            return
        try:
            mode = self.scope.get()
            limit = self.optional_number(self.limit, 'Postagens') if mode == 'count' else 0
            if mode == 'count' and not limit:
                raise ValueError('Informe quantas postagens quer copiar.')
            links = None
            if mode == 'range':
                links = (parse_post_link(self.first_link.get()), parse_post_link(self.last_link.get()))
                if links[0].message > links[1].message:
                    raise ValueError('O link inicial precisa vir antes do link final.')
            after = self.optional_number(self.after_id, 'Após o ID')
        except ValueError as error:
            messagebox.showwarning('Opções de cópia', str(error), parent=self.root)
            return
        new_topic = ''
        if target_topic == NEW_TOPIC:
            value = simpledialog.askstring('Novo tópico', 'Nome do novo tópico no destino', parent=self.root)
            if value is None:
                return
            new_topic = value.strip()
            if not 1 <= len(new_topic.encode('utf-8')) <= 128:
                messagebox.showwarning('Novo tópico', 'Informe um nome de até 128 bytes. Acentos e emojis ocupam mais espaço.', parent=self.root)
                return
        from_label = route_labels(source_name, source_topic)
        to_label = route_labels(target_name, new_topic or target_topic)
        details = f'Origem: {from_label}\nDestino: {to_label}'
        if limit:
            details += f'\nQuantidade: {limit} postagens ({self.order.get().lower()})'
        elif links:
            details += f'\nIntervalo: postagem {links[0].message} até {links[1].message}, incluindo as duas'
        else:
            details += '\nAlcance: todo o histórico disponível'
        if after:
            details += f'\nA partir do primeiro ID maior que {after}'
        details += f'\nPausa entre lotes: {self.pause.get()}\nEnvio sem identificação de encaminhamento.'
        if self.filter_text.strip():
            details += '\nFiltro de texto ativado.'
        if not messagebox.askyesno('Confirmar cópia', f'{details}\n\nIniciar agora?', parent=self.root):
            return
        job = dict(source=source_id, target=target_id, source_topic=source_topic_id,
                   target_topic=target_topic_id, source_forum=source_forum, target_forum=target_forum,
                   limit=limit, latest=self.order.get() == 'Mais recentes', links=links,
                   after_id=after, new_topic=new_topic, pause=int(self.pause.get().split()[0]), silent=self.silent.get(),
                   filter_mode=self.filter_mode, filter_text=self.filter_text)
        self.write_log(f'{from_label} → {to_label}')
        self.run('Lendo o histórico da origem…', lambda telegram: telegram.copy(job), self.write_log, stoppable=True)

    @staticmethod
    def optional_number(entry, field):
        value = entry.get().strip()
        if not value:
            return 0
        if not value.isdecimal() or len(value) > 10 or not 1 <= int(value) < 2**31:
            raise ValueError(f'Informe um número inteiro positivo em {field} ou deixe em branco.')
        return int(value)

    def run(self, status, action, ready, *, receive_updates=False, stoppable=False):
        self.busy = True
        self.stop.clear()
        self.status.set(status)
        self.set_controls(False)
        self.stop_button.state(['!disabled'] if stoppable else ['disabled'])
        auth = self.credentials

        def ask(title, prompt, secret=False):
            return self.request_ui('ask', title, prompt, secret)

        async def run_action():
            def emit(info):
                self.events.put(('log', info))

            prepare_dependency('telethon', 'telethon==1.45.0', 'a biblioteca do Telegram', emit)
            telegram = Telegram(auth, emit, self.stop, ask, receive_updates=receive_updates)
            try:
                await asyncio.wait_for(telegram.client.connect(), timeout=30)
                return await action(telegram)
            finally:
                await telegram.client.disconnect()

        def worker():
            try:
                result = asyncio.run(run_action())
            except Cancelled:
                self.events.put(('log', 'Operação cancelada.'))
            except Exception as error:
                self.events.put(('error', self.error_text(error)))
            else:
                self.events.put(('ready', (ready, result)))
            finally:
                self.events.put(('done', None))

        threading.Thread(target=worker, daemon=True).start()

    @staticmethod
    def error_text(error):
        details = {
            'ModuleNotFoundError': 'A dependência do Telegram está ausente. Abra pelo inicializador incluído.',
            'ChatForwardsRestrictedError': 'O Telegram bloqueou o encaminhamento deste conteúdo.',
            'ChatWriteForbiddenError': 'A conta não tem permissão para publicar no destino.',
            'ChatAdminRequiredError': 'O Telegram exige permissão de administração para esta operação.',
            'TopicClosedError': 'O tópico está fechado. Escolha um tópico aberto.',
            'ApiIdInvalidError': 'O API ID ou o API Hash foi recusado pelo Telegram.',
            'PhoneNumberInvalidError': 'Confira o número e o DDI do telefone. Para o Brasil, use +55 seguido de DDD e número.',
            'PhoneMigrateError': 'O Telegram redirecionou sua conta e não concluiu a conexão. Tente conectar novamente ou use QR Code.',
            'NetworkMigrateError': 'O Telegram redirecionou a conexão. Tente conectar novamente ou use QR Code.',
            'TimeoutError': 'O Telegram demorou a responder. Confira a conexão e tente entrar de novo.',
            'PhoneCodeExpiredError': 'O código expirou. Clique em Conectar para gerar um novo.',
            'PasswordHashInvalidError': 'A senha de verificação em duas etapas está incorreta.',
        }
        if type(error).__name__ in ('FloodWaitError', 'SlowModeWaitError'):
            return f'O Telegram pediu uma pausa de {error.seconds} s. Aguarde esse tempo antes de retomar.'
        return details.get(type(error).__name__, str(error) or type(error).__name__)

    def poll(self):
        try:
            for _ in range(20):
                event, value = self.events.get_nowait()
                if event == 'ask':
                    details, answer = value
                    if self.close_after_work:
                        answer.put(None)
                    else:
                        title, prompt, secret = details
                        options = {'show': '•'} if secret else {}
                        answer.put(simpledialog.askstring(title, prompt, parent=self.root, **options))
                elif event == 'qr':
                    self.display_qr(value)
                elif event == 'update':
                    self.show_updates(*value)
                elif event == 'log':
                    self.write_log(value)
                elif event == 'error':
                    self.write_log(f'Erro: {value}')
                    if not self.close_after_work:
                        messagebox.showerror('PeraGram', value, parent=self.root)
                elif event == 'ready':
                    callback, result = value
                    callback(result)
                elif event == 'done':
                    self.busy = False
                    if self.close_after_work:
                        self.root.destroy()
                        return
                    self.set_controls(True)
                    self.stop_button.state(['disabled'])
        except queue.Empty:
            pass
        self.root.after(75, self.poll)

    def set_controls(self, enabled):
        for button in self.login_buttons:
            button.state(['!disabled'] if enabled else ['disabled'])
        self.connect_button.state(['!disabled'] if enabled else ['disabled'])
        connected = enabled and bool(self.chats)
        self.start_button.state(['!disabled'] if connected else ['disabled'])
        for card in (self.source, self.target):
            card.populate(connected)

    def write_log(self, value):
        self.status.set(value)
        self.log.configure(state='normal')
        self.log.insert('end', value + '\n')
        end_line = int(self.log.index('end-1c').split('.')[0])
        if end_line > 450:
            self.log.delete('1.0', f'{end_line - 400}.0')
        self.log.see('end')
        self.log.configure(state='disabled')

    def request_stop(self):
        self.stop.set()
        self.stop_button.state(['disabled'])
        self.status.set('Parando após a operação em curso…')

    def close(self):
        if not self.busy:
            self.root.destroy()
        elif messagebox.askyesno('Fechar programa', 'Interromper a operação e fechar?', parent=self.root):
            self.close_after_work = True
            self.request_stop()


if __name__ == '__main__':
    enable_windows_dpi()
    main_window = tk.Tk()
    App(main_window)
    main_window.mainloop()
