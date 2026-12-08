# PeraGram 2.4

PeraGram copia mensagens disponíveis na sua conta entre grupos e canais do Telegram. É um aplicativo independente e usa a API do Telegram com as credenciais do usuário.

## Plataformas

- **Windows 10 e 11**. Interface desktop com painéis arredondados e controles de janela à direita. O executável é distribuído separadamente.
- **Linux**. Interface nativa GTK 4. Em Debian ou Ubuntu, instale o pacote com `sudo apt install ./peragram_2.4.0_all.deb`. Em outras distribuições, instale Python 3.10+, PyGObject, GTK 4 e pip e abra o código com `sh linux/run.sh`.
- **Android 7+ de 64 bits**. Interface Android nativa em Java. O núcleo Python fica dentro do APK via Chaquopy. Para instalar no celular, use o APK da execução bem-sucedida de **Compilar PeraGram**, na aba **Actions**. O APK de teste usa assinatura de depuração.

## Como usar

1. Em [Development Tools](https://my.telegram.org/apps), obtenha o API ID e o API Hash do seu aplicativo do Telegram. Esses dados e a sessão são salvos localmente, fora do código e dos pacotes.
2. Entre por número de celular ou escaneie o QR pelo Telegram em outro dispositivo.
3. Busque a origem e o destino, selecione os tópicos quando aplicável e escolha **Copiar tudo**, **Quantidade** ou **Entre links**.
4. Confira a rota e inicie. A pausa mínima oferecida é de 5 segundos entre lotes de até 20 mensagens. Esperas maiores pedidas pelo Telegram são respeitadas. Os envios usam a opção de ocultar a identificação de encaminhamento. Conteúdo protegido pelo Telegram é respeitado.

Em **Filtro de texto**, escolha **Linhas que começam com** ou **Trechos exatos** e preencha uma regra por linha. Por exemplo, `Download Alternativo:` no modo de linhas remove essa linha inteira. O filtro roda antes do envio e mantém o restante do texto e da legenda. **Verificar atualização** consulta as versões publicadas no GitHub e abre o download para o seu sistema.

Mantenha o aplicativo aberto durante a cópia no Android.

## Compilar

- Linux: `python3 linux/build_deb.py`.
- Android: JDK 17, Python 3.12, SDK 35 e Gradle 8.11.1. Execute `python -m pip wheel --wheel-dir android/app/wheels telethon==1.45.0` e `gradle -p android assembleDebug`.

`core/` tem o núcleo de transferência, `native/` tem a ponte assíncrona e `linux/` e `android/` têm as interfaces. O fluxo do GitHub Actions valida a abertura do GTK e compila o APK.
