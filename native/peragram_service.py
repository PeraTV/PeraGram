import asyncio
import json
import os
import queue
import threading

from telegram_core import (Cancelled, Telegram, data_dir, deployment_credentials,
                           load_credentials, parse_credentials, parse_post_link,
                           prepare_dependency, save_credentials)
from release_updates import check_release
from text_filter import compile_rules


class Service:
    def __init__(self, private_path=None):
        if private_path:
            os.environ['PERAGRAM_DATA_DIR'] = str(private_path)
        self.events = queue.Queue()
        self.cancelled = threading.Event()
        self.running = threading.Lock()
        self.answer_lock = threading.Lock()
        self.answer = None
        self.chat_map = {}
        self.credentials = deployment_credentials() or load_credentials()
        self.managed = bool(private_path)

    def configuration(self):
        return json.dumps({'configured': bool(self.credentials),
                           'session': (data_dir() / 'conta.session').exists()})

    def save(self, api_id, api_hash):
        try:
            credentials = parse_credentials(api_id.strip(), api_hash.strip())
            save_credentials(credentials)
            self.credentials = credentials
            return ''
        except (ValueError, OSError) as error:
            return str(error)

    def emit(self, kind, value=None):
        self.events.put({'kind': kind, 'value': value})

    def drain(self):
        result = []
        for _ in range(32):
            try:
                result.append(self.events.get_nowait())
            except queue.Empty:
                break
        return json.dumps(result, ensure_ascii=False)

    def ask(self, title, prompt, secret=False):
        self.check_stop()
        with self.answer_lock:
            self.answer = queue.Queue(maxsize=1)
            answer = self.answer
        self.emit('prompt', {'title': title, 'text': prompt, 'secret': secret})
        try:
            while True:
                self.check_stop()
                try:
                    return answer.get(timeout=0.25)
                except queue.Empty:
                    continue
        finally:
            with self.answer_lock:
                self.answer = None

    def respond(self, value):
        with self.answer_lock:
            if self.answer is not None:
                try:
                    self.answer.put_nowait(value)
                except queue.Full:
                    pass

    def stop(self):
        self.cancelled.set()

    def check_stop(self):
        if self.cancelled.is_set():
            raise Cancelled()

    def start(self, method, raw='{}'):
        if (not self.credentials and method != 'update') or not self.running.acquire(blocking=False):
            return False
        self.cancelled.clear()
        worker = threading.Thread(target=self.run, args=(method, raw), daemon=True)
        worker.start()
        return True

    def run(self, method, raw):
        try:
            params = json.loads(raw)
            if method == 'update':
                try:
                    self.emit('update', {'release': check_release(params['platform']), 'error': False})
                except Exception:
                    self.emit('update', {'release': None, 'error': True})
                return
            job = self.copy_job(params) if method == 'copy' else None
            if not self.managed:
                prepare_dependency('telethon', 'telethon==1.45.0', 'a biblioteca do Telegram',
                                   lambda text: self.emit('log', text))
            asyncio.run(self.connect(method, params, job))
        except Cancelled:
            self.emit('log', 'Operação cancelada.')
        except Exception as error:
            self.emit('error', self.error_text(error))
        finally:
            self.running.release()
            self.emit('done', method)

    async def connect(self, method, params, job):
        self.check_stop()
        telegram = Telegram(self.credentials, lambda text: self.emit('log', text), self.cancelled,
                            self.ask, receive_updates=method == 'qr')
        try:
            await asyncio.wait_for(telegram.client.connect(), timeout=30)
            if method in ('phone', 'qr', 'refresh'):
                if method == 'refresh' and not await telegram.client.is_user_authorized():
                    self.emit('login')
                    return
                name = await telegram.login(lambda: method if method != 'refresh' else None,
                                            lambda rows: self.emit('qr', rows))
                chats = await telegram.chats()
                self.chat_map = {pair[0]: (label, pair[1]) for label, pair in chats.items()}
                self.emit('chats', {'name': name, 'items': [dict(id=id_, label=label, forum=forum)
                          for id_, (label, forum) in self.chat_map.items()]})
            elif method == 'topics':
                self.emit('topics', {'side': params['side'], 'id': params['id'],
                                     'items': await telegram.topics(params['id'])})
            elif method == 'copy':
                self.emit('log', await telegram.copy(job))
            else:
                raise ValueError('Operação desconhecida.')
        finally:
            await telegram.client.disconnect()

    def copy_job(self, params):
        def number(key, minimum=0, maximum=2**31-1):
            value = params.get(key, 0)
            try:
                value = int(value) if value != '' else 0
            except (TypeError, ValueError):
                raise ValueError('Informe números inteiros para quantidade, pausa e ID.') from None
            if not minimum <= value <= maximum:
                raise ValueError('Revise a quantidade, o ID e a pausa entre lotes.')
            return value

        source, target = params.get('source'), params.get('target')
        if source not in self.chat_map or target not in self.chat_map:
            raise ValueError('Escolha o grupo de origem e o destino.')
        source_forum, target_forum = self.chat_map[source][1], self.chat_map[target][1]
        first_topic, last_topic = params.get('source_topic'), params.get('target_topic')
        new_topic = params.get('new_topic', '').strip() if target_forum else ''
        if (source_forum and not first_topic) or (target_forum and not (last_topic or new_topic)):
            raise ValueError('Selecione um tópico em cada grupo com tópicos.')
        if source == target and first_topic == last_topic and not new_topic:
            raise ValueError('Origem e destino precisam ser diferentes.')
        if len(new_topic.encode('utf-8')) > 128:
            raise ValueError('O nome do novo tópico ultrapassa o limite do Telegram.')
        mode = params.get('mode')
        if mode not in ('all', 'count', 'range'):
            raise ValueError('Escolha o tipo de cópia.')
        links = None
        if mode == 'range':
            links = parse_post_link(params.get('first', '')), parse_post_link(params.get('last', ''))
            if links[0].message > links[1].message:
                raise ValueError('O link inicial precisa vir antes do link final.')
        filter_mode, filter_text = params.get('filter_mode', 'line'), params.get('filter_text', '')
        compile_rules(filter_mode, filter_text)
        return dict(source=source, target=target, source_forum=source_forum, target_forum=target_forum,
                    source_topic=first_topic if source_forum else None, target_topic=last_topic if target_forum else None,
                    new_topic=new_topic, links=links, limit=number('count', 1) if mode == 'count' else 0,
                    latest=bool(params.get('latest', True)), after_id=number('after'), pause=number('pause', 5, 60),
                    silent=bool(params.get('silent', True)), filter_mode=filter_mode, filter_text=filter_text)

    @staticmethod
    def error_text(error):
        if type(error).__name__ in ('FloodWaitError', 'SlowModeWaitError'):
            return f'O Telegram pediu uma pausa de {error.seconds} s. Aguarde antes de retomar.'
        if isinstance(error, TimeoutError):
            return 'O Telegram demorou a responder. Confira sua conexão.'
        return str(error) or type(error).__name__
