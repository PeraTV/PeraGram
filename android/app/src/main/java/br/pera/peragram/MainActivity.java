package br.pera.peragram;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.Editable;
import android.text.TextWatcher;
import android.view.Gravity;
import android.view.View;
import android.view.WindowInsets;
import android.widget.*;

import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.File;
import java.text.Normalizer;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

public class MainActivity extends Activity {
    private static final int BG = 0xff0c1015, CARD = 0xff151e27, INK = 0xfff1f6f8,
            MUTED = 0xffa7bac4, LIME = 0xffc4fa55;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final List<Button> actions = new ArrayList<>();
    private PyObject service;
    private boolean busy;
    private String filterMode = "line", filterText = "";
    private JSONArray groups = new JSONArray();
    private final Route source = new Route(false), target = new Route(true);
    private TextView status, activityLog;
    private Button stopButton;
    private Spinner scope, pace;
    private EditText count, first, last, after;
    private CheckBox latest, silent;
    private AlertDialog qrDialog;
    private ImageView qrImage;
    private final Runnable tick = new Runnable() {
        @Override public void run() {
            poll();
            handler.postDelayed(this, 90);
        }
    };

    @Override public void onCreate(Bundle savedState) {
        super.onCreate(savedState);
        LinearLayout loading = page();
        loading.addView(label("PeraGram", 30, INK));
        loading.addView(label("Carregando…", 15, MUTED));
        new Thread(() -> {
            try {
                if (!Python.isStarted()) Python.start(new AndroidPlatform(getApplicationContext()));
                PyObject backend = Python.getInstance().getModule("peragram_service")
                        .callAttr("Service", new File(getFilesDir(), "session").getAbsolutePath());
                runOnUiThread(() -> {
                    if (isDestroyed()) return;
                    service = backend;
                    showLogin();
                    handler.post(tick);
                    JSONObject config = config();
                    if (config.optBoolean("configured") && config.optBoolean("session")) run("refresh", new JSONObject());
                });
            } catch (Exception error) {
                runOnUiThread(() -> notice("PeraGram", error.toString()));
            }
        }, "peragram-init").start();
    }

    @Override protected void onDestroy() {
        handler.removeCallbacks(tick);
        if (service != null) service.callAttr("stop");
        super.onDestroy();
    }

    private int dp(float value) { return Math.round(value * getResources().getDisplayMetrics().density); }

    private GradientDrawable surface(int fill, float radius) {
        GradientDrawable shape = new GradientDrawable();
        shape.setColor(fill);
        shape.setCornerRadius(dp(radius));
        return shape;
    }

    private LinearLayout column() {
        LinearLayout view = new LinearLayout(this);
        view.setOrientation(LinearLayout.VERTICAL);
        return view;
    }

    private LinearLayout page() {
        actions.clear();
        stopButton = null;
        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.setBackgroundColor(BG);
        LinearLayout content = column();
        scroll.addView(content);
        scroll.setOnApplyWindowInsetsListener((view, data) -> {
            android.graphics.Insets safe;
            if (android.os.Build.VERSION.SDK_INT >= 30) {
                safe = data.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout());
                content.setPadding(safe.left+dp(15), safe.top+dp(13), safe.right+dp(15), safe.bottom+dp(14));
            } else {
                content.setPadding(dp(15), dp(13), dp(15), dp(14));
            }
            return data;
        });
        setContentView(scroll);
        return content;
    }

    private LinearLayout card(LinearLayout parent) {
        LinearLayout view = column();
        view.setPadding(dp(15), dp(13), dp(15), dp(13));
        view.setBackground(surface(CARD, 26));
        LinearLayout.LayoutParams layout = new LinearLayout.LayoutParams(-1, -2);
        layout.setMargins(0, 0, 0, dp(11));
        parent.addView(view, layout);
        return view;
    }

    private TextView label(String title, int size, int color) {
        TextView label = new TextView(this);
        label.setText(title);
        label.setTextColor(color);
        label.setTextSize(size);
        label.setPadding(0, dp(5), 0, dp(6));
        if (size >= 20) label.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        return label;
    }

    private Button button(LinearLayout parent, String name, boolean accent, View.OnClickListener action) {
        Button button = new Button(this);
        button.setText(name);
        button.setAllCaps(false);
        button.setTextColor(accent ? 0xff142006 : INK);
        button.setBackground(surface(accent ? LIME : 0xff263441, 16));
        button.setMinHeight(dp(47));
        button.setPadding(dp(12), dp(9), dp(12), dp(9));
        button.setOnClickListener(action);
        LinearLayout.LayoutParams layout = new LinearLayout.LayoutParams(-1, -2);
        layout.setMargins(0, dp(3), 0, dp(4));
        parent.addView(button, layout);
        return button;
    }

    private EditText field(String hint, int input) {
        EditText editor = new EditText(this);
        editor.setHint(hint);
        editor.setSingleLine();
        editor.setInputType(input);
        return editor;
    }

    private Spinner spinner(LinearLayout parent, String... entries) {
        Spinner view = new Spinner(this);
        adapt(view, entries);
        parent.addView(view, new LinearLayout.LayoutParams(-1, dp(45)));
        return view;
    }

    private void adapt(Spinner spinner, String[] values) {
        ArrayAdapter<String> adapter = new ArrayAdapter<>(this, android.R.layout.simple_spinner_item, values);
        adapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
        spinner.setAdapter(adapter);
    }

    private CheckBox check(LinearLayout parent, String text, boolean checked) {
        CheckBox box = new CheckBox(this);
        box.setText(text);
        box.setChecked(checked);
        parent.addView(box);
        return box;
    }

    private void showLogin() {
        activityLog = null;
        LinearLayout container = card(page());
        ImageView mark = new ImageView(this);
        mark.setImageResource(R.drawable.peragram);
        LinearLayout.LayoutParams image = new LinearLayout.LayoutParams(dp(76), dp(76));
        image.gravity = Gravity.CENTER;
        container.addView(mark, image);
        container.addView(label("PeraGram", 28, LIME));
        actions.add(button(container, "Entrar com QR Code", true, v -> enter("qr")));
        actions.add(button(container, "Entrar com celular", false, v -> enter("phone")));
        button(container, "Configuração do aplicativo", false, v -> configure(null));
        button(container, "Tutorial", false, v -> tutorial());
        actions.add(button(container, "Verificar atualização", false, v -> checkUpdates()));
        status = label("Escolha como entrar no Telegram.", 14, MUTED);
        container.addView(status);
    }

    private void showTransfer(String user) {
        LinearLayout page = page();
        page.addView(label("PeraGram", 28, LIME));
        status = label("Conectado como " + user, 14, MUTED);
        page.addView(status);
        actions.add(button(page, "Atualizar grupos", false, v -> run("refresh", new JSONObject())));
        button(page, "Tutorial", false, v -> tutorial());
        actions.add(button(page, "Verificar atualização", false, v -> checkUpdates()));
        source.build(page); target.build(page);
        LinearLayout work = card(page);
        work.addView(label("O que copiar?", 20, INK));
        scope = spinner(work, "Copiar tudo", "Quantidade", "Entre links");
        count = field("Número de postagens", 2); work.addView(count);
        latest = check(work, "Mais recentes", true);
        first = field("Link inicial", 17); work.addView(first);
        last = field("Link final", 17); work.addView(last);
        after = field("Retomar após ID (opcional)", 2); work.addView(after);
        work.addView(label("Pausa entre lotes", 14, MUTED));
        pace = spinner(work, "5 s", "10 s", "20 s", "30 s", "60 s");
        silent = check(work, "Enviar sem notificar", true);
        Button filter = button(work, filterText.trim().isEmpty() ? "Filtro de texto" : "Filtro de texto · ativado",
                               false, v -> configureFilter((Button) v));
        actions.add(filter);
        work.addView(label("Sem identificação de encaminhamento", 14, LIME));
        actions.add(button(work, "Iniciar cópia", true, v -> confirm()));
        stopButton = button(work, "Parar", false, v -> service.callAttr("stop"));
        activityLog = label("Atividade", 14, MUTED);
        card(page).addView(activityLog);
        onSelection(scope, this::showScope);
        showScope();
        controls();
    }

    private void onSelection(Spinner view, Runnable change) {
        view.setOnItemSelectedListener(new android.widget.AdapterView.OnItemSelectedListener() {
            public void onItemSelected(android.widget.AdapterView<?> parent, View item, int position, long id) { change.run(); }
            public void onNothingSelected(android.widget.AdapterView<?> parent) { change.run(); }
        });
    }

    private void showScope() {
        int mode = scope.getSelectedItemPosition();
        count.setVisibility(mode == 1 ? View.VISIBLE : View.GONE);
        latest.setVisibility(mode == 1 ? View.VISIBLE : View.GONE);
        first.setVisibility(mode == 2 ? View.VISIBLE : View.GONE);
        last.setVisibility(mode == 2 ? View.VISIBLE : View.GONE);
    }

    private JSONObject config() {
        try { return new JSONObject(service.callAttr("configuration").toString()); }
        catch (JSONException error) { throw new IllegalStateException(error); }
    }

    private void enter(String method) {
        if (config().optBoolean("configured")) run(method, new JSONObject());
        else configure(method);
    }

    private void configure(String method) {
        LinearLayout panel = column();
        panel.setPadding(dp(20), 0, dp(20), 0);
        panel.addView(label("No Telegram Core, escolha Development Tools e use os dados do seu aplicativo.", 15, MUTED));
        button(panel, "Abrir Development Tools", false, v -> startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse("https://my.telegram.org/apps"))));
        EditText api = field("API ID", 2), hash = field("API Hash", 129);
        panel.addView(api); panel.addView(hash);
        new AlertDialog.Builder(this).setTitle("Configuração do aplicativo").setView(panel)
                .setNegativeButton("Cancelar", null).setPositiveButton("Salvar", (dialog, selected) -> {
                    String error = service.callAttr("save", api.getText().toString(), hash.getText().toString()).toString();
                    if (!error.isEmpty()) notice("Configuração", error);
                    else if (method != null) run(method, new JSONObject());
                }).show();
    }

    private void tutorial() {
        notice("Tutorial", "Em my.telegram.org, abra Your Telegram Core → Development Tools. Configure o API ID e o API Hash do seu aplicativo. Entre por celular ou escaneie o QR com outro dispositivo. Busque pelos grupos de origem e destino, escolha os tópicos e confirme a cópia. Mantenha o aplicativo aberto durante a transferência.");
    }

    private void confirm() {
        if (source.chat == null || target.chat == null) {
            notice("Escolha os grupos", "Selecione origem e destino.");
            return;
        }
        JSONObject job = object("source", source.chat.optLong("id"), "target", target.chat.optLong("id"),
                "source_topic", source.topicId(), "target_topic", target.topicId(), "new_topic", target.newName(),
                "mode", new String[]{"all", "count", "range"}[scope.getSelectedItemPosition()], "count", count.getText().toString(),
                "latest", latest.isChecked(), "first", first.getText().toString(), "last", last.getText().toString(),
                "after", after.getText().toString(), "pause", new int[]{5, 10, 20, 30, 60}[pace.getSelectedItemPosition()],
                "silent", silent.isChecked(), "filter_mode", filterMode, "filter_text", filterText);
        String route = source.chat.optString("label") + " → " + target.chat.optString("label");
        if (!filterText.trim().isEmpty()) route += "\nFiltro de texto ativado.";
        new AlertDialog.Builder(this).setTitle("Confirmar cópia")
                .setMessage(route)
                .setNegativeButton("Cancelar", null).setPositiveButton("Iniciar", (dialog, selected) -> run("copy", job)).show();
    }

    private void configureFilter(Button button) {
        LinearLayout panel = column();
        panel.setPadding(dp(18), 0, dp(18), 0);
        panel.addView(label("Uma regra por linha. Exemplo: Download Alternativo:", 14, MUTED));
        Spinner mode = spinner(panel, "Linhas que começam com", "Trechos exatos");
        mode.setSelection(filterMode.equals("line") ? 0 : 1);
        EditText editor = new EditText(this);
        editor.setInputType(android.text.InputType.TYPE_CLASS_TEXT | android.text.InputType.TYPE_TEXT_FLAG_MULTI_LINE);
        editor.setMinLines(3);
        editor.setMaxLines(6);
        editor.setGravity(Gravity.TOP);
        editor.setText(filterText);
        panel.addView(editor);
        new AlertDialog.Builder(this).setTitle("Filtro de texto").setView(panel)
                .setNegativeButton("Cancelar", null).setPositiveButton("Aplicar", (dialog, selected) -> {
                    String value = editor.getText().toString();
                    if (value.length() > 8000) {
                        notice("Filtro de texto", "As regras de texto devem ter até 8.000 caracteres.");
                        return;
                    }
                    filterMode = mode.getSelectedItemPosition() == 0 ? "line" : "snippet";
                    filterText = value;
                    button.setText(value.trim().isEmpty() ? "Filtro de texto" : "Filtro de texto · ativado");
                }).show();
    }

    private void checkUpdates() {
        run("update", object("platform", "android"));
    }

    private void showUpdates(JSONObject data) {
        JSONObject release = data.optJSONObject("release");
        if (release == null && !data.optBoolean("error")) {
            notice("Verificar atualização", "O PeraGram está atualizado para Android.");
            return;
        }
        String url = release == null ? "https://github.com/PeraTV/PeraGram/releases" : release.optString("url");
        String message = release == null ? "Não foi possível consultar o GitHub." :
                "Atualização " + release.optString("version") + " disponível.";
        new AlertDialog.Builder(this).setTitle("Verificar atualização").setMessage(message)
                .setNegativeButton("Fechar", null).setPositiveButton("Abrir no navegador", (dialog, selected) ->
                        startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)))).show();
    }

    private JSONObject object(Object... entries) {
        JSONObject data = new JSONObject();
        try {
            for (int i = 0; i < entries.length; i += 2)
                data.put((String) entries[i], entries[i+1] == null ? JSONObject.NULL : entries[i+1]);
        } catch (JSONException error) { throw new IllegalStateException(error); }
        return data;
    }

    private void run(String method, JSONObject input) {
        if (busy || !service.callAttr("start", method, input.toString()).toBoolean()) return;
        busy = true;
        if (status != null) status.setText("Processando…");
        controls();
    }

    private void controls() {
        for (Button button : actions) button.setEnabled(!busy);
        if (stopButton != null) stopButton.setEnabled(busy);
    }

    private void notice(String title, String message) {
        new AlertDialog.Builder(this).setTitle(title).setMessage(message).setPositiveButton("OK", null).show();
    }

    private void poll() {
        if (service == null || isDestroyed()) return;
        try {
            JSONArray events = new JSONArray(service.callAttr("drain").toString());
            for (int index = 0; index < events.length(); index++) {
                JSONObject event = events.getJSONObject(index);
                switch (event.optString("kind")) {
                    case "log":
                        String line = event.optString("value");
                        status.setText(line);
                        if (activityLog != null) {
                            String log = activityLog.getText() + "\n" + line;
                            activityLog.setText(log.length() > 7000 ? log.substring(log.length()-6500) : log);
                        }
                        break;
                    case "error":
                        status.setText(event.optString("value"));
                        notice("PeraGram", event.optString("value"));
                        break;
                    case "chats":
                        JSONObject chats = event.getJSONObject("value");
                        groups = chats.getJSONArray("items");
                        showTransfer(chats.optString("name"));
                        break;
                    case "topics":
                        JSONObject topic = event.getJSONObject("value");
                        (topic.optString("side").equals("target") ? target : source).setTopics(topic.getJSONObject("items"));
                        break;
                    case "login": showLogin(); break;
                    case "prompt": prompt(event.getJSONObject("value")); break;
                    case "qr": qr(event.optJSONArray("value")); break;
                    case "update": showUpdates(event.getJSONObject("value")); break;
                    case "done": busy = false; controls(); break;
                }
            }
        } catch (Exception error) { notice("PeraGram", error.toString()); }
    }

    private void prompt(JSONObject data) {
        LinearLayout form = column();
        form.setPadding(dp(21), 0, dp(21), 0);
        EditText value = field(data.optString("text"), data.optBoolean("secret") ? 129 : 3);
        form.addView(value);
        AlertDialog dialog = new AlertDialog.Builder(this).setTitle(data.optString("title"))
                .setMessage(data.optString("text")).setView(form)
                .setPositiveButton("Continuar", (d, i) -> service.callAttr("respond", value.getText().toString()))
                .setNegativeButton("Cancelar", (d, i) -> service.callAttr("stop"))
                .setOnCancelListener(d -> service.callAttr("stop")).create();
        dialog.show();
        value.requestFocus();
    }

    private void qr(JSONArray rows) throws JSONException {
        if (rows == null) {
            if (qrDialog != null) { qrDialog.dismiss(); qrDialog = null; }
            return;
        }
        if (qrDialog == null) {
            qrImage = new ImageView(this);
            qrImage.setAdjustViewBounds(true);
            qrImage.setMaxHeight(dp(280));
            qrDialog = new AlertDialog.Builder(this).setTitle("Escaneie em outro dispositivo")
                    .setMessage("Telegram → Configurações → Dispositivos → Conectar dispositivo")
                    .setView(qrImage).setNegativeButton("Cancelar", (d, i) -> service.callAttr("stop"))
                    .setOnCancelListener(d -> service.callAttr("stop")).show();
        }
        int side = rows.length();
        if (side == 0) { qrImage.setImageDrawable(null); return; }
        Bitmap bitmap = Bitmap.createBitmap(side, side, Bitmap.Config.ARGB_8888);
        for (int y = 0; y < side; y++) {
            JSONArray row = rows.getJSONArray(y);
            for (int x = 0; x < side; x++) bitmap.setPixel(x, y, row.getBoolean(x) ? Color.BLACK : Color.WHITE);
        }
        int factor = Math.max(1, dp(250) / side);
        qrImage.setImageBitmap(Bitmap.createScaledBitmap(bitmap, side * factor, side * factor, false));
    }

    private String key(String value) {
        return Normalizer.normalize(value.toLowerCase(Locale.ROOT), Normalizer.Form.NFKD).replaceAll("\\p{M}+", "");
    }

    private class Route {
        private final boolean destination;
        private JSONObject chat;
        private Button pick;
        private Spinner topics;
        private EditText newTopic;
        private final List<Long> ids = new ArrayList<>();

        Route(boolean destination) { this.destination = destination; }

        void build(LinearLayout parent) {
            chat = null;
            ids.clear();
            LinearLayout pane = card(parent);
            pane.addView(label(destination ? "Destino" : "Origem", 20, INK));
            pick = button(pane, "Buscar grupo ou canal", false, v -> choose());
            actions.add(pick);
            topics = spinner(pane);
            topics.setVisibility(View.GONE);
            newTopic = field("Nome do novo tópico", 1);
            newTopic.setVisibility(View.GONE);
            pane.addView(newTopic);
            onSelection(topics, () -> newTopic.setVisibility(destination && topics.getVisibility() == View.VISIBLE &&
                    topics.getSelectedItemPosition() >= 0 && topicId() == null ? View.VISIBLE : View.GONE));
        }

        Long topicId() {
            int index = topics.getSelectedItemPosition();
            return index >= 0 && index < ids.size() ? ids.get(index) : null;
        }

        String newName() { return newTopic.getVisibility() == View.VISIBLE ? newTopic.getText().toString() : ""; }

        void setTopics(JSONObject found) {
            List<String> names = new ArrayList<>();
            ids.clear();
            found.keys().forEachRemaining(name -> { names.add(name); ids.add(found.optLong(name)); });
            if (destination) { names.add("Criar novo tópico…"); ids.add(null); }
            adapt(topics, names.toArray(new String[0]));
        }

        void choose() {
            LinearLayout form = column();
            form.setPadding(dp(16), 0, dp(16), 0);
            EditText search = field("Digite parte do nome", 1);
            ListView list = new ListView(MainActivity.this);
            form.addView(search);
            form.addView(list, new LinearLayout.LayoutParams(-1, dp(320)));
            AlertDialog dialog = new AlertDialog.Builder(MainActivity.this)
                    .setTitle(destination ? "Buscar destino" : "Buscar origem").setView(form)
                    .setNegativeButton("Cancelar", null).create();
            List<JSONObject> matching = new ArrayList<>();
            Runnable filter = () -> {
                String needle = key(search.getText().toString().trim());
                List<String> labels = new ArrayList<>();
                matching.clear();
                for (int index = 0; index < groups.length() && matching.size() < 150; index++) {
                    JSONObject candidate = groups.optJSONObject(index);
                    if (candidate != null && key(candidate.optString("label")).contains(needle)) {
                        matching.add(candidate); labels.add(candidate.optString("label"));
                    }
                }
                list.setAdapter(new ArrayAdapter<>(MainActivity.this, android.R.layout.simple_list_item_1, labels));
            };
            search.addTextChangedListener(new TextWatcher() {
                public void beforeTextChanged(CharSequence text, int start, int count, int after) { }
                public void onTextChanged(CharSequence text, int start, int before, int count) { filter.run(); }
                public void afterTextChanged(Editable text) { }
            });
            list.setOnItemClickListener((parent, view, index, id) -> {
                chat = matching.get(index);
                pick.setText(chat.optString("label"));
                ids.clear();
                adapt(topics, new String[0]);
                newTopic.setVisibility(View.GONE);
                topics.setVisibility(chat.optBoolean("forum") ? View.VISIBLE : View.GONE);
                dialog.dismiss();
                if (chat.optBoolean("forum")) run("topics", object("id", chat.optLong("id"),
                                                                   "side", destination ? "target" : "source"));
            });
            filter.run();
            dialog.show();
        }
    }
}
