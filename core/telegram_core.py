import asyncio
import importlib.util
import inspect
import json
import os
import re
import subprocess
import sys
import unicodedata
from contextlib import aclosing
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from vendor.qrencoder import QR8bitByte, QRCode, QRErrorCorrectLevel
from text_filter import compile_rules, filter_text


class Cancelled(Exception):
    pass


def data_dir():
    override = os.environ.get('PERAGRAM_DATA_DIR')
    if override:
        path = Path(override)
    elif os.name == 'nt':
        base = Path(os.environ.get('LOCALAPPDATA', Path.home()))
        path = base / 'CopiaTelegram'
    else:
        base = Path(os.environ.get('XDG_DATA_HOME', Path.home() / '.local/share'))
        path = base / 'CopiaTelegram'
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def credential_file(path):
    try:
        info = json.loads(path.read_text(encoding='utf-8-sig'))
        return parse_credentials(str(info['api_id']), str(info['api_hash']))
    except (OSError, ValueError, KeyError, TypeError, OverflowError):
        return None


def deployment_credentials():
    configured_path = os.environ.get('COPIA_TELEGRAM_DEPLOY_CONFIG')
    path = Path(configured_path) if configured_path else Path(__file__).with_name('telegram-app.json')
    return credential_file(path)


def load_credentials():
    return credential_file(data_dir() / 'config.json')


def save_credentials(credentials, path=None):
    path = path or data_dir() / 'config.json'
    temp = path.with_suffix('.tmp')
    api_id, api_hash = credentials
    with os.fdopen(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w') as file:
        json.dump({'api_id': api_id, 'api_hash': api_hash}, file)
    temp.replace(path)


def parse_credentials(api_id, api_hash):
    if not api_id.isdecimal() or not 0 < int(api_id) < 2**31:
        raise ValueError('Informe o API ID numérico exibido em my.telegram.org.')
    if not re.fullmatch('[a-fA-F0-9]{32}', api_hash):
        raise ValueError('Informe o API Hash de 32 caracteres exibido em my.telegram.org.')
    return int(api_id), api_hash


def route_labels(selected, topic):
    return f'{selected} / {topic}' if topic else selected


def search_key(value):
    return ''.join(char for char in unicodedata.normalize('NFKD', value.casefold())
                   if not unicodedata.combining(char))


def qr_matrix(url):
    image = QRCode(None, QRErrorCorrectLevel.M)
    image.addData(QR8bitByte(url))
    image.make()
    width = image.getModuleCount() + 8
    return ([[False] * width for _ in range(4)] +
            [[False] * 4 + row + [False] * 4 for row in image.modules] +
            [[False] * width for _ in range(4)])


@dataclass(frozen=True)
class PostLink:
    chat: int | str
    message: int
    topic: int | None


def parse_post_link(value):
    value = value.strip()
    address = urlsplit(value if '://' in value else f'https://{value}')
    segments = address.path.strip('/').split('/')
    params = parse_qs(address.query, keep_blank_values=True)

    def number(part, maximum=2**31):
        if not part.isascii() or not part.isdecimal() or len(part) > 19 or not 0 < int(part) < maximum:
            raise ValueError('O link contém um ID de postagem ou tópico inválido.')
        return int(part)

    if address.scheme not in ('https', 'http') or address.netloc.casefold() not in ('t.me', 'telegram.me'):
        raise ValueError('Cole um link de postagem do Telegram, começando por t.me/.')
    if 'comment' in params:
        raise ValueError('Use o link da postagem no grupo de origem, sem o parâmetro de comentário.')
    if segments[0] == 's':
        segments = segments[1:]
    if not segments:
        raise ValueError('Cole o link de uma postagem específica do Telegram.')
    if segments[0] == 'c' and len(segments) >= 3:
        chat = number(segments[1], 2**63)
        parts = segments[2:]
    elif re.fullmatch(r'[a-zA-Z0-9_]+', segments[0]) and segments[0] != 'c':
        chat = segments[0].casefold()
        parts = segments[1:]
    else:
        raise ValueError('Cole o link de uma postagem específica do Telegram.')
    if len(parts) not in (1, 2):
        raise ValueError('Cole o link de uma postagem específica do Telegram.')
    message = number(parts[-1])
    topic = number(parts[0]) if len(parts) == 2 else None
    if 'thread' in params:
        query_topic = number(params['thread'][0])
        if topic is not None and topic != query_topic:
            raise ValueError('O link indica dois tópicos diferentes.')
        topic = query_topic
    return PostLink(chat, message, topic)


def prepare_dependency(module, requirement, label, emit):
    dependencies = data_dir() / 'dependencias-v1'
    if str(dependencies) not in sys.path:
        sys.path.insert(0, str(dependencies))
    if importlib.util.find_spec(module) is not None:
        return
    emit(f'Instalando {label}. Isso acontece no primeiro uso.')
    command = [sys.executable, '-m', 'pip', '--disable-pip-version-check', 'install',
               '--no-input', '--retries', '1', '--timeout', '15',
               '--target', str(dependencies), requirement]
    executable = Path(sys.executable)
    if executable.name.lower() == 'pythonw.exe':
        command[0] = str(executable.with_name('python.exe'))
    result = subprocess.run(command, capture_output=True, text=True, errors='replace', timeout=150,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode:
        raise RuntimeError(f'Falha ao instalar {label}. Confira sua conexão com o PyPI e tente novamente.')
    importlib.invalidate_caches()


class Telegram:
    def __init__(self, credentials, emit, stop, ask, *, receive_updates=False):
        from telethon import TelegramClient, errors, functions, types

        self.errors = errors
        self.functions = functions
        self.types = types
        self.emit = emit
        self.stop = stop
        self.ask = ask
        if os.name != 'nt':
            os.umask(0o077)
        self.client = TelegramClient(str(data_dir() / 'conta'), *credentials,
                                     receive_updates=receive_updates, request_retries=3,
                                     flood_sleep_threshold=0, connection_retries=1, timeout=12,
                                     raise_last_call_error=True)

    def check_stop(self):
        if self.stop.is_set():
            raise Cancelled()

    async def call(self, request):
        while True:
            self.check_stop()
            try:
                return await self.client(request)
            except (self.errors.FloodWaitError, self.errors.SlowModeWaitError) as error:
                await self.wait_telegram(error.seconds)

    async def wait_telegram(self, seconds):
        for remaining in range(max(1, seconds), 0, -1):
            self.check_stop()
            if remaining == seconds or remaining % 5 == 0:
                self.emit(f'Telegram pediu uma pausa. Faltam {remaining} s.')
            await asyncio.sleep(1)

    async def wait_between_batches(self, seconds):
        self.emit(f'Aguardando {seconds} s antes do próximo lote…')
        for _ in range(seconds):
            self.check_stop()
            await asyncio.sleep(1)
        self.check_stop()

    async def login(self, choose_method, show_qr):
        if not await self.client.is_user_authorized():
            method = choose_method()
            if method == 'qr':
                await self.login_qr(show_qr)
            elif method == 'phone':
                await self.login_phone()
            else:
                raise Cancelled()
        me = await self.client.get_me()
        if me is None or me.bot:
            raise ValueError('Conecte uma conta pessoal do Telegram.')
        return me.first_name or me.username or 'Telegram'

    async def login_phone(self):
        phone = self.ask('Número de telefone', 'Digite o número com DDI, por exemplo +55…')
        if not phone or not phone.strip():
            raise Cancelled()
        phone = phone.strip()
        self.check_stop()
        sent = await self.client.send_code_request(phone)
        for attempt in range(3):
            label = ('Digite o código enviado pelo Telegram.' if attempt == 0 else
                     'Código inválido. Confira o código e tente novamente.')
            code = self.ask('Código do Telegram', label, True)
            if not code:
                raise Cancelled()
            try:
                await self.client.sign_in(phone, code.strip(), phone_code_hash=sent.phone_code_hash)
                return
            except self.errors.PhoneCodeInvalidError:
                if attempt == 2:
                    raise
            except self.errors.SessionPasswordNeededError:
                await self.login_password()
                return

    async def login_password(self):
        self.check_stop()
        password = self.ask('Verificação em duas etapas', 'Digite sua senha do Telegram.', True)
        if not password:
            raise Cancelled()
        await self.client.sign_in(password=password)

    async def login_qr(self, show_qr):
        self.check_stop()
        self.emit('Solicitando o QR Code ao Telegram…')
        qr = await self.client.qr_login()
        try:
            for attempt in range(4):
                self.check_stop()
                rows = qr_matrix(qr.url)
                waiter = asyncio.create_task(qr.wait())
                try:
                    await asyncio.sleep(0)
                    show_qr(rows)
                    while not waiter.done():
                        self.check_stop()
                        await asyncio.wait({waiter}, timeout=0.25)
                    await waiter
                    return
                except asyncio.TimeoutError:
                    if attempt < 3:
                        show_qr([])
                        await qr.recreate()
                finally:
                    if not waiter.done():
                        waiter.cancel()
                        await asyncio.gather(waiter, return_exceptions=True)
        except self.errors.SessionPasswordNeededError:
            show_qr(None)
            await self.login_password()
            return
        finally:
            show_qr(None)
        raise ValueError('O tempo do QR Code acabou. Escolha Entrar com QR Code para gerar outro.')

    async def chats(self):
        result = {}
        async for dialog in self.client.iter_dialogs():
            self.check_stop()
            if dialog.is_group or dialog.is_channel:
                label = f'{dialog.name}  [{dialog.id}]'
                result[label] = (dialog.id, bool(getattr(dialog.entity, 'forum', False)))
        return dict(sorted(result.items(), key=lambda item: item[0].casefold()))

    async def forum_request(self, method, peer, **params):
        request = getattr(self.functions.messages, method, None)
        if request and 'peer' in inspect.signature(request).parameters:
            return await self.call(request(peer=peer, **params))
        request = getattr(self.functions.channels, method)
        return await self.call(request(channel=peer, **params))

    async def topics(self, chat_id):
        peer = await self.client.get_input_entity(chat_id)
        offset_date = offset_id = offset_topic = 0
        result = {}
        cursors = set()
        while True:
            page = await self.forum_request('GetForumTopicsRequest', peer, offset_date=offset_date,
                                            offset_id=offset_id, offset_topic=offset_topic, limit=100)
            topics = [topic for topic in page.topics if isinstance(topic, self.types.ForumTopic)]
            for topic in topics:
                result[f'{topic.title}  [{topic.id}]'] = topic.id
            if not topics or len(result) >= page.count:
                return result
            last = topics[-1]
            dates = {message.id: getattr(message, 'date', None) for message in page.messages}
            offset_topic, offset_id = last.id, last.top_message
            offset_date = last.date if page.order_by_create_date else dates.get(offset_id)
            if offset_date is None:
                top = await self.client.get_messages(peer, ids=offset_id)
                offset_date = getattr(top, 'date', None) or last.date
            cursor = (offset_topic, offset_id, offset_date)
            if cursor in cursors:
                raise RuntimeError('A paginação dos tópicos parou. Atualize e tente novamente.')
            cursors.add(cursor)

    async def create_topic(self, peer, title):
        result = await self.forum_request('CreateForumTopicRequest', peer, title=title)
        for update in getattr(result, 'updates', ()):
            message = getattr(update, 'message', None)
            if isinstance(getattr(message, 'action', None), self.types.MessageActionTopicCreate):
                return message.id
        raise RuntimeError('O Telegram não retornou o ID do tópico. Atualize a lista antes de tentar criar outro.')

    async def copy(self, job):
        rules = compile_rules(job.get('filter_mode'), job.get('filter_text', ''))
        source = await self.client.get_entity(job['source'])
        target = await self.client.get_entity(job['target'])
        if bool(getattr(source, 'forum', False)) != job['source_forum']:
            raise ValueError('O modo da origem não corresponde ao grupo no Telegram.')
        if bool(getattr(target, 'forum', False)) != job['target_forum']:
            raise ValueError('O modo do destino não corresponde ao grupo no Telegram.')
        if getattr(source, 'noforwards', False):
            raise ValueError('O grupo de origem bloqueia encaminhamentos.')
        source_peer = await self.client.get_input_entity(source)
        target_peer = await self.client.get_input_entity(target)
        destination = job['target_topic']
        topic = job['source_topic']
        after_id, end_id = job['after_id'], None
        if job['links']:
            first, last = job['links']
            await self.validate_links(source, source_peer, topic, first, last)
            after_id = max(after_id, first.message - 1)
            end_id = last.message
        count = 0
        posts = 0
        skipped = 0
        queued_posts = 0
        last_id = job['after_id']
        batch = []

        async def before_send():
            nonlocal destination
            if job['new_topic'] and destination is None:
                destination = await self.create_topic(target_peer, job['new_topic'])
                self.emit(f'Tópico criado no destino. ID {destination}.')
            if count and job['pause']:
                await self.wait_between_batches(job['pause'])

        async def flush():
            nonlocal posts, count, last_id, queued_posts
            if not batch:
                return
            await before_send()
            await self.forward(source_peer, target_peer, destination, batch, job)
            count += len(batch)
            posts += queued_posts
            last_id = batch[-1]
            self.emit(f'{posts} postagens copiadas ({count} mensagens). Último ID de origem: {last_id}.')
            batch.clear()
            queued_posts = 0

        try:
            if job['limit'] and job['latest']:
                self.emit('Localizando as postagens mais recentes…')
                after_id, end_id = await self.latest_window(source_peer, topic, after_id, job['limit'])
            async with aclosing(self.message_groups(source_peer, topic, after_id, end_id, include_messages=bool(rules))) as groups:
                async for group in groups:
                    self.check_stop()
                    ids = group if not rules else [message.id for message in group]
                    filtered = ([filter_text(message.message or '', message.entities, rules) for message in group]
                                if rules else [])
                    altered = rules and any(text != (message.message or '')
                                            for message, (text, _) in zip(group, filtered))
                    if altered:
                        await flush()
                        request = self.filtered_request(target_peer, destination, group, filtered, job['silent'])
                        if request is None:
                            skipped += 1
                            last_id = ids[-1]
                            self.emit(f'Postagem {last_id} ignorada porque o texto ficou vazio.')
                        else:
                            await before_send()
                            if destination is not None and destination != 1 and request.reply_to is None:
                                request.reply_to = self.types.InputReplyToMessage(reply_to_msg_id=destination)
                            await self.send_filtered(request, ids)
                            count += len(ids)
                            posts += 1
                            last_id = ids[-1]
                            self.emit(f'Postagem {last_id} copiada com o filtro de texto.')
                    else:
                        if len(batch) + len(ids) > 20:
                            await flush()
                        batch.extend(ids)
                        queued_posts += 1
                    if job['limit'] and posts + skipped + queued_posts >= job['limit']:
                        break
            await flush()
        except Cancelled:
            return f'Cópia interrompida. {posts} copiadas, {skipped} ignoradas. Último ID processado: {last_id}.'
        except Exception:
            self.emit(f'{posts} postagens confirmadas antes da falha. Último ID processado: {last_id}.')
            raise
        return f'Cópia concluída. {posts} postagens copiadas ({count} mensagens), {skipped} ignoradas. Último ID processado: {last_id}.'

    def filtered_request(self, target, topic, group, filtered, silent):
        from telethon import utils

        if any(getattr(message, 'noforwards', False) for message in group):
            raise ValueError('O Telegram bloqueia a cópia desta postagem protegida.')
        reply = self.types.InputReplyToMessage(reply_to_msg_id=topic) if topic not in (None, 1) else None
        args = dict(peer=target, reply_to=reply, silent=silent)
        media = []
        for message in group:
            attachment = message.media
            if isinstance(attachment, (self.types.MessageMediaPhoto, self.types.MessageMediaDocument)):
                media.append(utils.get_input_media(attachment))
            elif attachment is None or isinstance(attachment, self.types.MessageMediaWebPage):
                media.append(None)
            else:
                raise ValueError(f'O filtro não consegue copiar a mídia da postagem {message.id}.')
        if len(group) > 1:
            if any(item is None for item in media):
                raise ValueError(f'O filtro não consegue reconstruir o álbum da postagem {group[0].id}.')
            album = [self.types.InputSingleMedia(media=item, message=text, entities=entities)
                     for item, (text, entities) in zip(media, filtered)]
            return self.functions.messages.SendMultiMediaRequest(multi_media=album, **args)
        text, entities = filtered[0]
        if media[0] is not None:
            return self.functions.messages.SendMediaRequest(media=media[0], message=text, entities=entities, **args)
        if text.strip():
            return self.functions.messages.SendMessageRequest(message=text, entities=entities, no_webpage=True, **args)
        return None

    async def send_filtered(self, request, ids):
        result = await self.call(request)
        if len(ids) == 1 and isinstance(result, self.types.UpdateShortSentMessage):
            return
        confirmed = {update.id for update in getattr(result, 'updates', ())
                     if isinstance(update, self.types.UpdateMessageID)}
        if len(confirmed) != len(ids):
            raise RuntimeError(f'Não foi possível confirmar toda a postagem editada {ids[-1]}. Confira o destino antes de retomar.')

    async def validate_links(self, source, peer, topic, first, last):
        if first.message > last.message:
            raise ValueError('O link inicial precisa apontar para uma postagem anterior ou igual à final.')
        names = {getattr(source, 'username', '') or ''}
        names.update(item.username for item in getattr(source, 'usernames', None) or () if item.active)
        names = {name.casefold() for name in names}
        for link in (first, last):
            matches_source = link.chat == source.id if isinstance(link.chat, int) else link.chat in names
            if not matches_source:
                raise ValueError('Os dois links precisam ser do grupo ou canal de origem selecionado.')
            if link.topic is not None and topic is not None and link.topic != topic:
                raise ValueError('Um dos links aponta para outro tópico da origem.')
        ids = list(dict.fromkeys([first.message, last.message]))
        messages = await self.client.get_messages(peer, ids=ids)
        if len(messages) != len(ids):
            raise ValueError('Uma postagem do intervalo foi apagada ou está indisponível.')
        for message in messages:
            if not isinstance(message, self.types.Message):
                raise ValueError('Uma postagem do intervalo foi apagada ou está indisponível.')
            if topic is not None and self.message_topic(message) != topic:
                raise ValueError('As postagens inicial e final precisam pertencer ao tópico selecionado.')

    async def latest_window(self, peer, topic, after_id, quantity):
        first, last = after_id + 1, 0
        count = 0
        async with aclosing(self.message_groups(peer, topic, after_id, reverse=False)) as groups:
            async for ids in groups:
                first = ids[-1]
                if count == 0:
                    last = ids[0]
                count += 1
                if count >= quantity:
                    break
        return first - 1, last

    async def message_groups(self, peer, topic, after_id, end_id=None, *, reverse=True, include_messages=False):
        if end_id is not None and end_id <= after_id:
            return
        current = []
        album = None
        max_id = end_id + 1 if end_id is not None and end_id < 2**31 - 1 else 0
        reply_to = topic if topic not in (None, 1) else None
        async with aclosing(self.history(peer, reply_to, after_id, max_id, reverse)) as messages:
            async for message in messages:
                if not isinstance(message, self.types.Message) or message.id <= after_id:
                    continue
                if end_id is not None and message.id > end_id:
                    continue
                if topic == 1 and self.message_topic(message) != 1:
                    continue
                grouped_id = message.grouped_id
                if current and (grouped_id is None or album != grouped_id):
                    yield current
                    current = []
                current.append(message if include_messages else message.id)
                album = grouped_id
        if current:
            yield current

    async def history(self, peer, reply_to, min_id, max_id, reverse):
        while True:
            try:
                async for message in self.client.iter_messages(peer, reverse=reverse, min_id=min_id, max_id=max_id,
                                                               reply_to=reply_to, wait_time=1):
                    self.check_stop()
                    if message.id <= min_id or (max_id and message.id >= max_id):
                        continue
                    if reverse:
                        min_id = message.id
                    else:
                        max_id = message.id
                    yield message
                return
            except self.errors.FloodWaitError as error:
                await self.wait_telegram(error.seconds)

    @staticmethod
    def message_topic(message):
        reply = message.reply_to
        if not getattr(reply, 'forum_topic', False):
            return 1
        return getattr(reply, 'reply_to_top_id', None) or getattr(reply, 'reply_to_msg_id', None) or 1

    async def forward(self, source, target, topic, ids, job):
        result = await self.call(self.functions.messages.ForwardMessagesRequest(
            from_peer=source, to_peer=target, id=ids, top_msg_id=topic if topic != 1 else None,
            silent=job['silent'], drop_author=True))
        updates = getattr(result, 'updates', ())
        confirmed = {update.random_id for update in updates if isinstance(update, self.types.UpdateMessageID)}
        if len(confirmed) != len(ids):
            raise RuntimeError(f'O Telegram confirmou {len(confirmed)} de {len(ids)} neste lote (IDs {ids[0]} a {ids[-1]}). Confira o destino antes de retomar.')
        posted_ids = {update.id for update in updates if isinstance(update, self.types.UpdateMessageID)}
        for update in updates:
            message = getattr(update, 'message', None)
            if getattr(message, 'id', None) in posted_ids and getattr(message, 'fwd_from', None):
                raise RuntimeError('O Telegram devolveu uma postagem com identificação de encaminhamento. Confira o último lote no destino.')
