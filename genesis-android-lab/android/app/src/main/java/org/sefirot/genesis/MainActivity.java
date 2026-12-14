package org.sefirot.genesis;

import android.app.Activity;
import android.os.Bundle;
import android.content.Intent;
import android.net.Uri;
import android.graphics.Color;
import android.view.View;
import android.widget.*;
import android.app.job.*;
import org.json.*;
import java.io.*;
import java.nio.ByteBuffer;
import java.nio.charset.CodingErrorAction;
import java.nio.charset.StandardCharsets;
import java.util.Locale;
import java.util.concurrent.*;

public class MainActivity extends Activity {
    private static final ExecutorService IO=Executors.newSingleThreadExecutor();
    private static final int SPORTS=101,SCHEDULE=102,FT=103,EXPORT=104,DC=105,SOS=106,RESTORE=107,EXPORT_CHECKPOINT=108;
    private LinearLayout layout;
    private TextView input,status;
    private Spinner mode;
    private EditText season;
    private String sports,schedule,ft,dc,sos;
    private boolean busy;
    private final java.util.ArrayList<Button> buttons=new java.util.ArrayList<>();
    private final String[] tabs={"Главная","Матчи","Аналитический интеллект","Память","Автопилот","Статистика","Лаборатория","Настройки"};
    private final LinearLayout[] pages=new LinearLayout[tabs.length];
    private ScrollView scroll;
    private LinearLayout body, qualityPanel;
    private TextView card,details;
    private int current;
    private static final Object PERIODIC_LOCK=new Object();
    private static final String PERIODIC_PREFS="genesis_job_policy";
    private static final String PERIODIC_PAUSED="operator_paused";
    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        LinearLayout shell=new LinearLayout(this);
        shell.setOrientation(LinearLayout.VERTICAL);
        shell.setBackgroundColor(0xff101923);
        shell.setPadding(dp(16),dp(12),dp(16),dp(8));
        if(android.os.Build.VERSION.SDK_INT>=35) shell.setOnApplyWindowInsetsListener((v,i)->{
            v.setPadding(dp(16)+i.getSystemWindowInsetLeft(),i.getSystemWindowInsetTop()+dp(8),dp(16)+i.getSystemWindowInsetRight(),i.getSystemWindowInsetBottom());return i;});
        layout=shell;
        String version;
        try{version=getPackageManager().getPackageInfo(getPackageName(),0).versionName;}
        catch(android.content.pm.PackageManager.NameNotFoundException e){version=null;}
        text("SEFIROT   /   GENESIS"+(version==null?"":"     "+version)).setTextColor(0xff6de4c5);
        Button menu=new Button(this);
        menu.setText("Разделы    ▾");menu.setAllCaps(false);
        menu.setOnClickListener(v->new android.app.AlertDialog.Builder(this).setTitle("Перейти в раздел")
            .setSingleChoiceItems(tabs,current,(d,i)->{d.dismiss();navigate(i);}).show());
        buttons.add(menu);shell.addView(menu);
        button("Центр матчей",this::matchCenterMenu);
        status=text("Исследовательский режим");status.setTextSize(14);
        scroll=new ScrollView(this);
        body=new LinearLayout(this);body.setOrientation(LinearLayout.VERTICAL);scroll.addView(body);
        shell.addView(scroll,new LinearLayout.LayoutParams(-1,0,1));
        layout=body;
        card=text("");card.setTextIsSelectable(true);card.setLineSpacing(dp(3),1);
        android.graphics.drawable.GradientDrawable bg=new android.graphics.drawable.GradientDrawable();
        bg.setColor(0xff203549);bg.setCornerRadius(dp(14));card.setBackground(bg);
        card.setPadding(dp(16),dp(14),dp(16),dp(14));
        page(0);
        button("Матчи",()->navigate(1));button("Автопилот",()->navigate(4));
        button("Аналитический интеллект",()->navigate(2));
        button("Память",()->navigate(3));button("Статистика",()->navigate(5));
        button("Лаборатория",()->navigate(6));button("Настройки",()->navigate(7));
        page(1);
        button("OpenLigaDB · включить автонаблюдение",this::automatic);
        button("OpenLigaDB · обновить",()->providerAction("provider_sync"));
        button("Выбрать тур вручную",this::providerWatch);
        text("Бундеслига · OpenLigaDB (ODbL 1.0)\nhttps://www.openligadb.de/\nВыбор тура или автонаблюдения включает фоновую проверку. Наличие матча в расписании не означает наличия прогноза.");
        page(2);
        input=text("Выберите матч в Лаборатории для отдельного расчёта.");
        mode=new Spinner(this);String[] modes={"STANDARD","ADVANCED","EXPERT","GENESIS"};
        mode.setAdapter(new ArrayAdapter<String>(this,android.R.layout.simple_spinner_dropdown_item,modes));
        mode.setContentDescription("Глубина анализа");layout.addView(mode);
        button("Сохранённый анализ RESEARCH",()->readCards("insights"));
        button("Рассчитать по файлу из Лаборатории",()->submit("run"));
        button("Сравнить модели",()->submit("compare_models"));
        button("Зафиксировать до матча",()->submit("seal"));button("Оценить по FT",()->submit("score"));
        button("Данные для расчёта",()->navigate(6));
        page(3);
        button("Профили команд",()->readCards("memory"));
        button("Архив игроков, тренеров и событий",()->archiveLookup("overview",""));
        final String[] archiveKinds={"team","player","coach","fixture"};
        Spinner historicalKind=new Spinner(this);
        historicalKind.setAdapter(new ArrayAdapter<String>(this,android.R.layout.simple_spinner_dropdown_item,
            new String[]{"Клуб","Игрок","Тренер","Матч"}));
        historicalKind.setContentDescription("Тип исторического профиля");
        layout.addView(historicalKind);
        EditText historicalQuery=new EditText(this);
        historicalQuery.setHint("Клуб, игрок или ID Wyscout");
        historicalQuery.setSingleLine(true);
        historicalQuery.setFilters(new android.text.InputFilter[]{new android.text.InputFilter.LengthFilter(64)});
        layout.addView(historicalQuery);
        button("Найти в архиве Wyscout",()->archiveLookup(archiveKinds[historicalKind.getSelectedItemPosition()],historicalQuery.getText().toString()));
        button("Исследовательские прогнозы",()->readCards("insights"));
        button("Локальный журнал",()->submit("journal"));
        button("Экспорт текущего SQLite",()->createBackupDocument(EXPORT,"genesis-history.sqlite3"));
        button("Архив чемпионатов · команды и сезоны",this::historicalLeague);
        button("Происхождение архива чемпионатов",()->providerAction("history_catalog"));
        button("Состояние автокопии",()->task(this::checkpointStatus));
        button("Сохранить автокопию отдельно",()->task(()->{
            JSONObject got=checkpointInfo();
            if(!got.optString("status").equals("CHECKPOINT_AVAILABLE"))return checkpointStatus(got);
            runOnUiThread(()->{if(!isDestroyed())createBackupDocument(EXPORT_CHECKPOINT,"genesis-auto-checkpoint.sqlite3");});
            return checkpointStatus(got);
        }));
        button("Восстановить автокопию в пустой журнал",()->task(()->{
            JSONObject got=new JSONObject(Engine.dispatch(this,new JSONObject().put("action","restore_checkpoint").toString()));
            return got.optString("status").equals("CHECKPOINT_MISSING")?"Проверенной автокопии пока нет.":restored(got);
        }));
        button("Восстановить SQLite из файла",()->pick(RESTORE));
        text("Автокопия хранится внутри приложения и не переживёт его удаление. Для отдельного хранения экспортируй её вручную.");
        text("Копия сохраняет журналы VERIFIED и RESEARCH отдельно, вместе с сохранённой памятью. Очередь и настройки не входят.");
        page(4);
        button("Состояние автопилота",()->providerAction("autopilot_status"));
        button("Локальная проверка без сети",()->providerAction("offline_source_audit"));
        button("OpenLigaDB · включить автонаблюдение",this::automatic);
        button("Включить периодическую проверку",()->{
            boolean enabled=enablePeriodic();
            status.setText(enabled?"Проверка запланирована.":"Не удалось включить проверку.");
            if(enabled)providerAction("autopilot_status");
        });
        button("Проверить очередь сейчас",()->submit("poll"));
        button("Поставить матч в очередь",()->submit("queue"));button("Добавить FT в очередь",()->submit("queue_ft"));
        button("Отключить фоновую проверку",this::stopPeriodic);
        text("Android может отложить запуск. Получение тура не заменяет независимую сверку источников.");
        page(5);
        button("Обновить центр качества",()->providerAction("quality_center"));
        text("Средние по оценённым матчам без синтетики. Чем ниже Brier и Log Loss, тем меньше ошибка. Это не доказательство превосходства модели.");
        page(6);
        button("Демо · синтетические данные",()->task(()->{try(InputStream in=getAssets().open("demo.json")){sports=decode(in);schedule=ft=dc=sos=null;return "Демо загружено. Перейдите к расчёту. Это не реальный матч.";}}));
        button("Перейти к расчёту",()->navigate(2));
        button("Импорт матча JSON",()->pick(SPORTS));button("Импорт расписания JSON",()->pick(SCHEDULE));button("Импорт FT JSON",()->pick(FT));
        season=new EditText(this);season.setHint("Сезон для сравнения моделей (необязательно)");season.setInputType(android.text.InputType.TYPE_CLASS_NUMBER);layout.addView(season);
        button("Импорт замороженного DC",()->pick(DC));button("Импорт замороженного SOS",()->pick(SOS));
        button("Показать / скрыть технический ответ",()->details.setVisibility(details.getVisibility()==View.VISIBLE?View.GONE:View.VISIBLE));
        details=text("");details.setTextSize(13);details.setTextIsSelectable(true);details.setVisibility(View.GONE);
        page(7);
        button("OpenLigaDB · выбрать тур",this::providerWatch);
        button("OpenLigaDB · отключить",()->providerAction("provider_stop"));
        button("Отключить фоновую проверку",this::stopPeriodic);
        button("Настройки Android",()->startActivity(new Intent(android.provider.Settings.ACTION_APPLICATION_DETAILS_SETTINGS,Uri.parse("package:"+getPackageName()))));
        qualityPanel=new LinearLayout(this);qualityPanel.setOrientation(LinearLayout.VERTICAL);qualityPanel.setVisibility(View.GONE);body.addView(qualityPanel);
        setContentView(shell);
        IO.execute(()->{
            try{Engine.dispatch(this,"{\"action\":\"research_seed\"}");}catch(Exception ignored){}
        });
        navigate(saved==null?0:saved.getInt("page",0));
        IO.execute(()->{
            synchronized(PERIODIC_LOCK){
                android.content.SharedPreferences pref=getSharedPreferences(PERIODIC_PREFS,MODE_PRIVATE);
                if(getSystemService(JobScheduler.class).getPendingJob(719)!=null){
                    // Upgrade only from observed scheduling, not provider consent alone.
                    if(!pref.contains(PERIODIC_PAUSED))pref.edit().putBoolean(PERIODIC_PAUSED,false).commit();
                    return;
                }
                if(!pref.contains(PERIODIC_PAUSED)||periodicPaused())return;
            }
            try {
                JSONObject local=cards("home").optJSONObject("calendar");
                if(local!=null&&local.optBoolean("consent_enabled"))ensurePeriodic();
            }catch(Exception ignored){}
        });
    }
    @Override protected void onSaveInstanceState(Bundle b){super.onSaveInstanceState(b);b.putInt("page",current);}
    @Override public void onBackPressed(){if(current==0)super.onBackPressed();else if(!busy)navigate(0);}
    void page(int i){
        layout=pages[i]=new LinearLayout(this);layout.setOrientation(LinearLayout.VERTICAL);
        body.addView(layout);
    }
    void navigate(int i){
        if(busy)return;
        qualityPanel.setVisibility(View.GONE);card.setVisibility(View.VISIBLE);
        current=i;
        status.setText(tabs[i]);
        for(int k=0;k<tabs.length;k++)pages[k].setVisibility(k==i?View.VISIBLE:View.GONE);
        String[] notes={"Бундеслига · исследовательский режим\n\nНачните с раздела «Матчи». Для фоновой проверки откройте «Автопилот».",
            "Выберите автоматическое наблюдение или конкретный тур. Загрузка требует интернета.",
            "Вероятности исходов и выводы Совета появятся здесь после расчёта.",
            "Загрузка локальных записей…","Загрузка состояния очереди…","Расчёт показателей…",
            "Демонстрация и ручная проверка. Импорт матча сбрасывает связанные файлы.",
            "Наблюдение за источником и периодическая проверка выключаются отдельно."};
        card.setText(notes[i]);details.setVisibility(View.GONE);
        if(i==0)readCards("home");
        if(i==1)readCards("matches");
        if(i==2)readCards("insights");
        if(i==3)readCards("memory");
        if(i==5)providerAction("quality_center");
        if(i==4)providerAction("autopilot_status");
        scroll.scrollTo(0,0);
    }
    void automatic(){
        task(()->{
            return watchAndSync(new JSONObject().put("action","provider_watch").put("automatic",true));
        });
    }
    private boolean periodicPaused(){
        return getSharedPreferences(PERIODIC_PREFS,MODE_PRIVATE).getBoolean(PERIODIC_PAUSED,false);
    }
    private boolean ensurePeriodic(){
        synchronized(PERIODIC_LOCK){
            return !periodicPaused()&&(getSystemService(JobScheduler.class).getPendingJob(719)!=null||PollWorker.schedule(this));
        }
    }
    private boolean enablePeriodic(){
        boolean enabled;
        synchronized(PERIODIC_LOCK){
            boolean saved=getSharedPreferences(PERIODIC_PREFS,MODE_PRIVATE).edit().putBoolean(PERIODIC_PAUSED,false).commit();
            enabled=saved&&ensurePeriodic();
        }
        if(enabled)runOnUiThread(()->{if(!isDestroyed())CompletionNotifier.request(this);});
        return enabled;
    }
    void stopPeriodic(){
        boolean saved;
        synchronized(PERIODIC_LOCK){
            saved=getSharedPreferences(PERIODIC_PREFS,MODE_PRIVATE).edit().putBoolean(PERIODIC_PAUSED,true).commit();
            getSystemService(JobScheduler.class).cancel(719);
        }
        status.setText(saved?"Периодическая проверка отключена.":"Задача отменена; настройку отключения не удалось сохранить.");
    }
    String watchAndSync(JSONObject config)throws Exception{
        JSONObject consent=new JSONObject(Engine.dispatch(this,config.toString()));
        if(!"OPENLIGA_WATCH_ENABLED".equals(consent.optString("status")))return consent.toString(2);
        enablePeriodic();
        return syncAndDisplay();
    }
    JSONObject cards(String section)throws Exception{
        return new JSONObject(Engine.dispatch(this,new JSONObject().put("action","research_view").put("section",section).toString()));
    }
    void readCards(String section){task(()->cards(section).toString(2));}
    String syncAndDisplay()throws Exception{
        JSONObject got=new JSONObject(Engine.dispatch(this,"{\"action\":\"provider_sync\"}"));
        try{got.put("cards",cards("matches"));}catch(Exception ignored){}
        return got.toString(2);
    }
    void providerAction(String op) { task(()->op.equals("provider_sync")?syncAndDisplay():
        new JSONObject(Engine.dispatch(this,new JSONObject().put("action",op).toString())).toString(2)); }
    void providerWatch() {
        LinearLayout area=new LinearLayout(this);area.setOrientation(LinearLayout.VERTICAL);area.setPadding(dp(20),0,dp(20),0);
        EditText providerSeason=new EditText(this), day=new EditText(this);
        providerSeason.setHint("Год начала сезона");day.setHint("Тур (1–34)");
        providerSeason.setInputType(android.text.InputType.TYPE_CLASS_NUMBER);
        day.setInputType(android.text.InputType.TYPE_CLASS_NUMBER);area.addView(providerSeason);area.addView(day);
        new android.app.AlertDialog.Builder(this).setTitle("OpenLigaDB · Бундеслига")
            .setMessage("Приложение получает публичный снимок выбранного тура и попробует включить периодическую проверку Android. Её можно отключить отдельно.")
            .setView(area).setNegativeButton("Отмена",null).setPositiveButton("Сохранить",(d,w)->{
                final String y=providerSeason.getText().toString().trim(), n=day.getText().toString().trim();
                task(()->{
                    JSONObject config=new JSONObject().put("action","provider_watch").put("season",Integer.parseInt(y)).put("matchday",Integer.parseInt(n));
                    return watchAndSync(config);
                });
            }).show();
    }
    int dp(int n){return (int)(n*getResources().getDisplayMetrics().density+.5f);}
    TextView text(String s){TextView t=new TextView(this);t.setText(s);t.setTextSize(16);t.setTextColor(Color.rgb(215,225,237));t.setPadding(0,dp(8),0,dp(8));layout.addView(t);return t;}
    void heading(String s){TextView t=text(s);t.setTextSize(23);t.setTextColor(Color.rgb(155,211,255));}
    void button(String s,Runnable r){Button b=new Button(this);b.setText(s);b.setAllCaps(false);b.setOnClickListener(v->{if(!busy)r.run();});layout.addView(b);buttons.add(b);}
    void pick(int code){Intent i=new Intent(Intent.ACTION_OPEN_DOCUMENT).setType("*/*").addCategory(Intent.CATEGORY_OPENABLE);startActivityForResult(i,code);}
    static String decode(InputStream in)throws Exception{ByteArrayOutputStream b=new ByteArrayOutputStream();byte[] buf=new byte[8192];int n;while((n=in.read(buf))!=-1){if(b.size()+n>690000)throw new IOException("Файл слишком большой");b.write(buf,0,n);}return StandardCharsets.UTF_8.newDecoder().onMalformedInput(CodingErrorAction.REPORT).onUnmappableCharacter(CodingErrorAction.REPORT).decode(ByteBuffer.wrap(b.toByteArray())).toString();}
    void archiveLookup(String kind,String query){
        task(()->FootballArchiveCards.render(new JSONObject(Engine.dispatch(this,new JSONObject()
            .put("action","football_archive").put("kind",kind).put("query",query).toString()))));
    }
    interface Job{String run()throws Exception;}
    void task(Job j){busy=true;for(Button b:buttons)b.setEnabled(false);status.setText("Выполняется…");IO.execute(()->{String result;boolean ok;try{result=j.run();ok=true;}catch(Exception e){result="Операция не выполнена: "+e.getMessage();ok=false;}final String shown=result;final boolean success=ok;runOnUiThread(()->{if(isDestroyed())return;busy=false;for(Button b:buttons)b.setEnabled(true);status.setText(tabs[current]+(success?"":" · ошибка"));input.setText("Матч: "+(sports==null?"—":"✓")+"  Расписание: "+(schedule==null?"—":"✓")+"  FT: "+(ft==null?"—":"✓")+"  DC/SOS: "+(dc==null?"—":"✓")+"/"+(sos==null?"—":"✓"));details.setText(shown);try{show(new JSONObject(shown));}catch(JSONException e){qualityPanel.setVisibility(View.GONE);card.setVisibility(View.VISIBLE);card.setText(shown);}scroll.scrollTo(0,0);});});}
    void submit(String action){final String selected=mode.getSelectedItem().toString(), year=season.getText().toString().trim();task(()->{
        JSONObject q=new JSONObject().put("action",action);
        if(action.equals("run")||action.equals("compare_models")||action.equals("seal")||action.equals("queue")){if(sports==null)throw new IOException("Выбери матч");q.put("sports",sports);}
        if(action.equals("run")||action.equals("compare_models")){if(action.equals("run"))q.put("mode",selected);if((action.equals("compare_models")||selected.equals("GENESIS"))&&(dc!=null||sos!=null||!year.isEmpty())){if(dc==null||sos==null||year.isEmpty())throw new IOException("Нужны DC, SOS и сезон");q.put("artifacts",new JSONArray().put(dc).put(sos));q.put("season",Integer.parseInt(year));}}
        if(action.equals("seal")||action.equals("queue")){if(schedule==null)throw new IOException("Выбери расписание");q.put("schedule",schedule);}
        if(action.equals("score")||action.equals("queue_ft")){if(ft==null)throw new IOException("Выбери FT");q.put("ft",ft);}
        JSONObject result=new JSONObject(Engine.dispatch(this,q.toString()));
        return result.toString(2);
    });}
    private JSONObject checkpointInfo()throws JSONException{
        return new JSONObject(Engine.dispatch(this,new JSONObject().put("action","checkpoint_status").toString()));
    }
    private String checkpointStatus()throws JSONException{return checkpointStatus(checkpointInfo());}
    private String checkpointStatus(JSONObject got)throws JSONException{
        if(!got.optString("status").equals("CHECKPOINT_AVAILABLE"))return "Проверенной автокопии пока нет.";
        return "Последняя проверенная автокопия: "+ResearchCards.epoch(got.getLong("saved_at_ms"))+
               "\nХранится только в приложении. Чтобы сохранить при переустановке, экспортируй копию отдельно.";
    }
    private void createBackupDocument(int request,String name){
        Intent i=new Intent(Intent.ACTION_CREATE_DOCUMENT).setType("application/vnd.sqlite3")
                .addCategory(Intent.CATEGORY_OPENABLE).putExtra(Intent.EXTRA_TITLE,name);
        startActivityForResult(i,request);
    }
    private String exportBackup(Uri uri, InputStream source, boolean checkpoint)throws IOException{
        try(InputStream in=source;OutputStream out=getContentResolver().openOutputStream(uri,"wt")){
            if(out==null)throw new IOException("Нет доступа к файлу");
            byte[] bytes=new byte[8192];int n;
            while((n=in.read(bytes))!=-1)out.write(bytes,0,n);
            out.flush();
        }
        return checkpoint?"Проверенная автокопия экспортирована.":"Копия журнала и RESEARCH экспортирована.";
    }
    private static String restored(JSONObject got)throws JSONException{
        return "Журнал восстановлен. Матчей: "+got.getInt("matches")+
               ". Записей RESEARCH: "+got.optInt("research_records")+". Необработанная очередь в копию не входит.";
    }
    @Override protected void onActivityResult(int request,int result,Intent data){super.onActivityResult(request,result,data);if(result!=RESULT_OK||data==null||data.getData()==null)return;Uri uri=data.getData();task(()->{if(request==EXPORT)return exportBackup(uri,new FileInputStream(Engine.backup(this)),false);
        if(request==EXPORT_CHECKPOINT)return exportBackup(uri,Engine.openCheckpoint(this),true);
        if(request==RESTORE)return restoreFromDocument(uri);String s;try(InputStream in=getContentResolver().openInputStream(uri)){if(in==null)throw new IOException("Нет доступа к файлу");s=decode(in);}new JSONObject(s);switch(request){case SPORTS:sports=s;schedule=ft=dc=sos=null;break;case SCHEDULE:schedule=s;break;case FT:ft=s;break;case DC:dc=s;break;case SOS:sos=s;break;default:throw new IOException("Неизвестный запрос");}return "JSON загружен. Валидация при операции ядра.";});}
    String restoreFromDocument(Uri uri)throws Exception{
        File staged=File.createTempFile("genesis-restore-", ".sqlite3", getCacheDir());
        try {
            try(InputStream in=getContentResolver().openInputStream(uri);FileOutputStream out=new FileOutputStream(staged)){
                if(in==null)throw new IOException("Нет доступа к файлу");
                byte[] buf=new byte[8192];int n;long bytes=0;
                while((n=in.read(buf))!=-1){bytes+=n;if(bytes>32L*1024*1024)throw new IOException("Копия больше 32 МиБ");out.write(buf,0,n);}
                out.getFD().sync();
            }
            JSONObject got=new JSONObject(Engine.restore(this,staged.getAbsolutePath()));
            return restored(got);
        } finally {staged.delete();}
    }

    private static String probabilities(JSONObject p){
        if(p==null||p.isNull("HOME")||p.isNull("DRAW")||p.isNull("AWAY"))return "Нет расчёта";
        return String.format(Locale.ROOT,"П1 %.1f%%   ·   X %.1f%%   ·   П2 %.1f%%",
            100*p.optDouble("HOME"),100*p.optDouble("DRAW"),100*p.optDouble("AWAY"));
    }
    private static String label(String code){
        switch(code){
            case "WAIT_COOLDOWN":return "Пауза между запросами";
            case "OPENLIGA_UNAVAILABLE":return "Источник недоступен";
            case "OPENLIGA_WATCH_DISABLED":return "Наблюдение выключено";
            case "OPENLIGA_CACHE_LIMIT":return "Кэш заполнен";
            case "WAIT_CURRENT_GROUP_MATCH":return "Тур и сезон не совпали";
            case "WAIT_HTTP":return "Сервер не выдал данные";
            case "CAPTURED":return "Снимок получен";
            case "SETTLEMENT_REFRESHED":return "Проверены исходы предыдущего тура";
            case "PROVIDER_UNCHANGED":case "REVALIDATED_CACHE":return "Изменений нет";
            case "SECOND_SOURCE_REQUIRED":return "Нужна независимая сверка";
            case "NO_JOBS":return "Очередь пуста";
            case "SEALED":return "Прогноз зафиксирован";
            case "QUEUED":case "FT_QUEUED":return "Добавлено в очередь";
            case "NO_FROZEN_FIT":return "Нет сохранённой модели";
            case "BASELINE_UNAVAILABLE":return "Недостаточно данных для расчёта";
            case "POLL_UNAVAILABLE":return "Очередь недоступна";
            case "RESEARCH_PROCESSED":return "Записи RESEARCH проверены";
            case "RESEARCH_NO_FRESH_OBSERVATION":return "Нет свежего наблюдения для расчёта";
            case "RESEARCH_STALE_CAPTURE":return "Снимок слишком старый";
            case "RESEARCH_UNAVAILABLE":return "Исследовательский расчёт недоступен";
            case "RESEARCH_HISTORY_CONFLICT":return "Исследование приостановлено: конфликт истории";
            case "BASELINE_V1":return "Пуассон";
            case "ELO_DAVIDSON_RECEIPT_V1":return "Elo–Davidson";
            case "DC_DYNAMIC_V1":return "Dixon–Coles";
            case "SOS_LITE_V1":return "SOS";
            default:return code;
        }
    }
    private static String scoreLine(JSONObject s){
        JSONArray pair=s.optJSONArray("regulation_score");
        if(pair==null||pair.length()!=2)return "Оценки нет";
        return String.format(Locale.ROOT,"Итог %d:%d   ·   Brier %.3f   ·   Log Loss %.3f",
            pair.optInt(0),pair.optInt(1),s.optDouble("brier_sum_1x2"),s.optDouble("log_loss"));
    }
    private static String fixture(JSONObject m){
        if(m==null)return "";
        return m.optString("home_name",m.optString("home"))+"  —  "+m.optString("away_name",m.optString("away"))+
            "\n"+deviceTime(m.optString("kickoff"));
    }
    private String journal(JSONArray rows){
        int n=0,count=0,demo=0;
        double b=0,l=0;
        StringBuilder lines=new StringBuilder();
        for(int i=0;i<rows.length();i++){
            JSONObject row=rows.optJSONObject(i);if(row==null)continue;
            boolean real=Boolean.FALSE.equals(row.opt("synthetic"));
            JSONObject s=row.optJSONObject("score");
            if(real){count++;if(s!=null){b+=s.optDouble("brier_sum_1x2");l+=s.optDouble("log_loss");n++;}}
            else demo++;
            if(current==3)lines.append("\n\n").append(real?"Исследование":"Синтетика").append(" · ").append(row.optString("name"))
                .append("\n").append(deviceTime(row.optString("at"))).append("\n").append(probabilities(row.optJSONObject("probabilities")))
                .append("\n").append(s==null?"Ожидается результат":scoreLine(s));
        }
        String summary="Прогнозов: "+count+"   ·   Оценено: "+n+"\nСинтетика отдельно: "+demo;
        if(current==5)summary+=n==0?"\n\nДля сравнения пока нет оценок.":String.format(Locale.ROOT,"\n\nСредний Brier   %.3f\nСредний Log Loss   %.3f",b/n,l/n);
        return summary+lines;
    }
    private static String worker(JSONObject w){
        if(w==null||(w.isNull("at")&&w.isNull("poll_finished_at")))return "Нет отметки запуска";
        String result=deviceTime(w.isNull("at")?w.optString("poll_finished_at"):w.optString("at"))+"\n"+label(w.optString("status"));
        JSONObject o=w.optJSONObject("outcomes");
        if(o!=null)for(java.util.Iterator<String> it=o.keys();it.hasNext();){
            String key=it.next();result+="\n"+label(key)+": "+o.optInt(key);
        }
        return result;
    }
    private static String council(JSONObject c){
        if(c==null||c.optJSONObject("roles")==null)return "";
        JSONObject roles=c.optJSONObject("roles");
        String[] ids={"chief_analyst","mathematician","tactician","scout","statistician","simulator","context_analyst","critic","researcher","historian","data_inspector","football_events_expert"};
        String[] names={"Главный аналитик","Математик","Тактик","Скаут","Статистик","Сценарии счёта","Контекст","Критик","Исследователь","Историк","Инспектор данных","События"};
        StringBuilder result=new StringBuilder("\n\nСовет аналитиков");
        for(int i=0;i<ids.length;i++){
            JSONObject role=roles.optJSONObject(ids[i]);if(role==null)continue;
            JSONObject m=role.optJSONObject("metrics");
            String note="нет заключения";
            if(m!=null&&"COMPUTED".equals(role.optString("status"))){
                note="анализ выполнен";
                if(m.has("used"))note="учтено матчей: "+m.optInt("used");
                if(m.has("entropy_bits"))note=String.format(Locale.ROOT,"энтропия %.2f бит",m.optDouble("entropy_bits"));
                if(m.has("disagreement"))note=!m.optBoolean("challenger_comparison_available")?"нет сравнения":m.optBoolean("disagreement")?"модели расходятся":"явного расхождения нет";
                if(m.has("both_teams_score"))note=String.format(Locale.ROOT,"обе забьют %.1f%%",100*m.optDouble("both_teams_score"));
                if(m.has("covered_mass"))note=String.format(Locale.ROOT,"покрытие %.1f%%",100*m.optDouble("covered_mass"));
            }
            result.append("\n").append(names[i]).append(": ").append(note);
        }
        return result.toString();
    }

    private static String deviceTime(String utc){return ResearchCards.time(utc);}
    private static String cooldownReason(String code){
        switch(code){
            case "SERVER_BACKOFF":return "Ответ сервера: интервал увеличен";
            case "TRANSPORT_BACKOFF":return "Ошибка соединения: ожидаем безопасного повтора";
            case "ROUND_VALIDATION_BACKOFF":return "Не удалось подтвердить сезон или тур";
            case "NORMAL_CADENCE":return "Обычный интервал по правилам источника";
            case "RESERVED_BEFORE_REQUEST":return "Предыдущая попытка уже зарезервировала интервал";
            default:return "Пауза сохранена; старая версия не фиксировала причину";
        }
    }
    private static String networkReason(String code){
        switch(code){
            case "DNS":return "DNS: Android не разрешил имя источника";
            case "NO_ROUTE":return "Нет сетевого маршрута от устройства";
            case "CONNECT_FAILED":return "Не установлено TCP-соединение";
            case "CONNECT_TIMEOUT":return "Таймаут подключения";
            case "HEADERS_TIMEOUT":return "Таймаут ожидания HTTP-ответа";
            case "READ_TIMEOUT":return "Таймаут чтения ответа";
            case "TLS_CERTIFICATE":return "Android не подтвердил TLS-сертификат";
            case "TLS_HANDSHAKE":return "Не завершено установление TLS";
            case "ANDROID_PERMISSION":return "Android отклонил сетевую операцию";
            case "HTTPS_PROTOCOL":return "Ошибка протокола HTTPS";
            case "ENCODING":case "EMPTY_BODY":case "BODY_LIMIT":case "BODY_DEADLINE":
                return "Ответ получен, но не прошёл проверку: "+code;
            case "ANDROID_BRIDGE":case "ANDROID_TRANSPORT":return "Сбой сетевого слоя приложения: "+code;
            default:return "Транспорт не уточнил причину: "+code;
        }
    }
    private static String offlineSourceAudit(JSONObject o){
        StringBuilder t=new StringBuilder("Локальная диагностика · без запроса к источнику");
        JSONObject snap=o.optJSONObject("snapshot");
        if(snap!=null){
            String state=snap.optString("state");
            if("DISABLED".equals(state))t.append("\nНаблюдение выключено.");
            else if("ABSENT".equals(state))t.append("\nНет локального снимка тура.");
            else if("UNAVAILABLE".equals(state))t.append("\nХранилище календаря недоступно или не прошло проверку.");
            else {
                t.append("STALE".equals(state)?"\nСнимок устарел.":"\nЛокальный снимок не старше 12 часов.");
                t.append("\nПолучен: ").append(deviceTime(snap.optString("observed_at")));
                t.append("\nМатчей в снимке: ").append(snap.optInt("fixtures"));
                t.append(" · с будущим стартом: ").append(snap.optInt("scheduled_future"));
                t.append(" · с исходом из одного источника: ").append(snap.optInt("finished_single_source"));
            }
        }
        JSONObject rate=o.optJSONObject("rate");
        if(rate!=null){
            String state=rate.optString("state");
            if("WAIT_LOCAL_FLOOR".equals(state))t.append("\nИнтервал по сохранённому состоянию ещё не истёк.");
            else if("LOCAL_FLOOR_ELAPSED".equals(state))t.append("\nЛокальный интервал истёк. Это не подтверждает запуск или разрешение источника.");
            else if("NO_LOCAL_RECEIPT".equals(state))t.append("\nЛокальной отметки интервала нет. Это не разрешение на запрос.");
            else if("UNAVAILABLE".equals(state))t.append("\nСостояние интервала не подтверждено.");
            if(!rate.isNull("not_before"))t.append("\nНе раньше: ").append(deviceTime(rate.optString("not_before")));
            JSONObject failure=rate.optJSONObject("last_failure");
            if(failure!=null){
                if(failure.has("failure_count"))
                    t.append("\nСохранённый счётчик ошибок: ").append(failure.optInt("failure_count"));
                switch(failure.optString("reason")){
                    case "TRANSPORT_BACKOFF":t.append("\nОснование отметки: транспортный интервал.");break;
                    case "SERVER_BACKOFF":t.append("\nОснование отметки: серверный интервал.");break;
                    case "ROUND_VALIDATION_BACKOFF":t.append("\nОснование отметки: состояние тура.");break;
                    default:break;
                }
                if(failure.has("last_attempt_utc"))
                    t.append("\nВремя начала по квитанции: ").append(deviceTime(failure.optString("last_attempt_utc")));
                if(failure.has("elapsed_since_attempt_seconds"))
                    t.append("\nПрошло с записанного начала, мин: ").append(failure.optLong("elapsed_since_attempt_seconds")/60);
                switch(failure.optString("last_stage")){
                    case "current_group":t.append("\nЭтап: определение текущего тура.");break;
                    case "change_marker":t.append("\nЭтап: проверка даты изменения тура.");break;
                    case "matchday_snapshot":t.append("\nЭтап: получение снимка тура.");break;
                    default:break;
                }
                if(failure.has("http_status"))
                    t.append("\nСохранённый HTTP-ответ: ").append(failure.optInt("http_status"));
                else t.append("\nКод HTTP в локальной записи отсутствует.");
                if("TRANSPORT_BACKOFF".equals(failure.optString("reason"))){
                    if(failure.has("network_diagnostic"))
                        t.append("\nПоследняя ошибка: ").append(networkReason(failure.optString("network_diagnostic")));
                    t.append("\nДлительность соединения не сохранена. Причина сбоя и ответ источника не подтверждены.");
                }
            }
        }
        return t.append("\nСвежий HTTPS-ответ и фоновое выполнение этим экраном не проверяются. VERIFIED не присваивается.").toString();
    }

    private static String androidWorker(JSONObject os){
        long start=os.optLong("started_at_ms"), end=os.optLong("completed_at_ms"), stop=os.optLong("stopped_at_ms");
        if(start<=0&&end<=0&&stop<=0)return "Фоновое выполнение ещё не подтверждено.";
        StringBuilder lines=new StringBuilder();
        if(start>0)lines.append("Запуск: ").append(ResearchCards.epoch(start));
        if(end>0)lines.append("\n").append(start>end?"Предыдущее завершение: ":"Завершение: ").append(ResearchCards.epoch(end));
        if(stop>0&&stop>=Math.max(start,end))lines.append("\nОстановлено Android: ").append(ResearchCards.epoch(stop));
        if(os.has("provider_status"))lines.append("\nНаблюдение при завершении: ").append(label(os.optString("provider_status")));
        if(os.has("research_status"))lines.append("\nИсследование при завершении: ").append(label(os.optString("research_status")));
        if(os.has("next_attempt_utc"))lines.append("\nНе раньше: ").append(deviceTime(os.optString("next_attempt_utc")));
        if(os.has("cooldown_reason"))lines.append("\n").append(cooldownReason(os.optString("cooldown_reason")));
        if(os.has("network_diagnostic"))lines.append("\n").append(networkReason(os.optString("network_diagnostic")));
        return lines.toString();
    }
    private static final String[] ARCHIVE_SEASONS={"2025-26","2024-25","2023-24","2022-23","2021-22","2020-21","2019-20","2018-19","2017-18"};
    private void historicalLeague(){
        String[] codes={"en.1","de.1","es.1","it.1","fr.1"};
        String[] names={"АПЛ","Бундеслига","Ла Лига","Серия А","Лига 1"};
        String[] seasons=ARCHIVE_SEASONS;
        LinearLayout filters=new LinearLayout(this);filters.setOrientation(LinearLayout.VERTICAL);filters.setPadding(dp(20),0,dp(20),0);
        Spinner league=new Spinner(this), year=new Spinner(this);
        league.setAdapter(new ArrayAdapter<>(this,android.R.layout.simple_spinner_dropdown_item,names));
        year.setAdapter(new ArrayAdapter<>(this,android.R.layout.simple_spinner_dropdown_item,seasons));
        league.setContentDescription("Чемпионат");year.setContentDescription("Сезон");
        EditText query=new EditText(this);query.setSingleLine(true);query.setHint("Команда (необязательно)");
        query.setFilters(new android.text.InputFilter[]{new android.text.InputFilter.LengthFilter(80)});
        filters.addView(league);filters.addView(year);filters.addView(query);
        new android.app.AlertDialog.Builder(this).setTitle("Архив OpenFootball").setView(filters).setNegativeButton("Отмена",null)
            .setPositiveButton("Показать",(d,w)->{
                String code=codes[league.getSelectedItemPosition()], s=seasons[year.getSelectedItemPosition()], q=query.getText().toString();
                task(()->Engine.dispatch(this,new JSONObject().put("action","historical_league").put("league",code).put("season",s).put("query",q).toString()));
            }).show();
    }
    private static String historicalTotals(JSONArray a){
        return a==null?"—":a.optInt(0)+" игр · "+a.optInt(1)+"–"+a.optInt(2)+"–"+a.optInt(3)+" · "+a.optInt(4)+":"+a.optInt(5);
    }
    private static String historicalTable(JSONObject o){
        int n=o.optInt("matches"), expected=o.optInt("expected");
        String league=o.optString("league");
        switch(league){case "en.1":league="АПЛ";break;case "de.1":league="Бундеслига";break;case "es.1":league="Ла Лига";break;case "it.1":league="Серия А";break;case "fr.1":league="Лига 1";break;}
        StringBuilder s=new StringBuilder(league).append(" · ").append(o.optString("season")).append("\n")
            .append(n).append(" / ").append(expected).append(" архивных матчей · ").append(o.optInt("total_teams")).append(" команд · ").append(o.optInt("goals")).append(" голов")
            .append("\nOpenFootball · CC0 1.0 · архивный счёт источника, не VERIFIED.")
            .append("\nРасчёт по доступным матчам, не официальная таблица. Очки без турнирных санкций.");
        JSONArray outcomes=o.optJSONArray("outcomes");
        if(outcomes!=null)s.append("\nПобеды хозяев / ничьи / победы гостей: ").append(outcomes.optInt(0)).append(" / ").append(outcomes.optInt(1)).append(" / ").append(outcomes.optInt(2));
        if(n<expected)s.append("\nНет включённого счёта: ").append(expected-n);
        JSONArray teams=o.optJSONArray("teams");
        if(teams!=null&&teams.length()==0)s.append("\n\nКоманды по этому запросу не найдены.");
        if(teams!=null)for(int i=0;i<teams.length();i++){
            JSONObject x=teams.optJSONObject(i);if(x==null)continue;
            s.append("\n\n").append(x.optString("name")).append(" · ").append(x.optInt("points")).append(" очков\n")
                .append(historicalTotals(x.optJSONArray("total"))).append(" (В–Н–П, голы)");
            if(!o.optString("query").isEmpty()){
                s.append("\nДома: ").append(historicalTotals(x.optJSONArray("home"))).append("\nВ гостях: ").append(historicalTotals(x.optJSONArray("away")));
                JSONArray recent=x.optJSONArray("recent");
                if(recent!=null)for(int k=0;k<recent.length();k++){
                    JSONObject r=recent.optJSONObject(k);if(r==null)continue;
                    s.append("\n").append(r.optString("date")).append(" · ").append(r.optString("opponent")).append(" · ").append(r.optInt("gf")).append(":").append(r.optInt("ga")).append(" (счёт команды)");
                }
            }
        }
        return s.append("\n\nСнимок: ").append(deviceTime(o.optString("observed_at")))
            .append("\nВерсия источника: ").append(o.optString("commit"))
            .append("\nSHA-256 снимка сезона: ").append(o.optString("source_sha256")).toString();
    }
    private static String archiveCatalog(JSONObject o){
        String[] codes={"en.1","de.1","es.1","it.1","fr.1"};
        String[] names={"АПЛ","Бундеслига","Ла Лига","Серия А","Лига 1"};
        StringBuilder out=new StringBuilder("История чемпионатов · OpenFootball (CC0)\n")
            .append(o.optInt("historical_ft")).append(" архивных результатов · ")
            .append(o.optInt("fixtures_only")).append(" без счёта · ").append(o.optInt("quarantined")).append(" исключено")
            .append("\nСнимок получен: ").append(deviceTime(o.optString("as_of")))
            .append("\nИстория для ретроспективы. Не свежий календарь и не VERIFIED.");
        JSONArray rows=o.optJSONArray("sources");
        if(rows!=null)for(int i=0;i<codes.length;i++){
            out.append("\n\n").append(names[i]);
            for(int k=0;k<rows.length();k++){
                JSONObject r=rows.optJSONObject(k);
                if(r==null||!codes[i].equals(r.optString("league")))continue;
                out.append("\n").append(r.optString("season")).append(" · ")
                    .append(r.optInt("historical_ft")).append(" / ").append(r.optInt("expected"));
            }
        }
        return out.toString();
    }
    private void matchCenterMenu(){
        new android.app.AlertDialog.Builder(this).setTitle("Центр матчей")
            .setItems(new String[]{"Архив пяти чемпионатов","Локальный календарь и RESEARCH"},(d,i)->{
                if(i==0)matchCenterFilters();else matchCenterIndex("live","","","",0);
            }).setNegativeButton("Отмена",null).show();
    }
    private void matchCenterFilters(){
        String[] leagues={"АПЛ","Бундеслига","Ла Лига","Серия А","Лига 1"};
        String[] codes={"en.1","de.1","es.1","it.1","fr.1"};
        String[] seasons=ARCHIVE_SEASONS;
        LinearLayout form=new LinearLayout(this);form.setOrientation(LinearLayout.VERTICAL);form.setPadding(dp(20),0,dp(20),0);
        Spinner league=new Spinner(this), season=new Spinner(this);
        league.setAdapter(new ArrayAdapter<>(this,android.R.layout.simple_spinner_dropdown_item,leagues));
        season.setAdapter(new ArrayAdapter<>(this,android.R.layout.simple_spinner_dropdown_item,seasons));
        league.setContentDescription("Чемпионат");season.setContentDescription("Сезон");
        EditText query=new EditText(this);query.setSingleLine(true);query.setHint("Команда или дата (необязательно)");
        query.setFilters(new android.text.InputFilter[]{new android.text.InputFilter.LengthFilter(80)});
        form.addView(league);form.addView(season);form.addView(query);
        new android.app.AlertDialog.Builder(this).setTitle("Найти архивный матч").setView(form)
            .setNegativeButton("Отмена",null).setPositiveButton("Матчи",(d,w)->matchCenterIndex("archive",
                codes[league.getSelectedItemPosition()],seasons[season.getSelectedItemPosition()],query.getText().toString(),0)).show();
    }
    private void matchCenterIndex(String scope,String league,String season,String query,int offset){
        task(()->Engine.dispatch(this,new JSONObject().put("action","match_center_index").put("scope",scope)
            .put("league",league).put("season",season).put("query",query).put("offset",offset).toString()));
    }
    private void matchCenterDetail(String id){
        task(()->Engine.dispatch(this,new JSONObject().put("action","match_center").put("id",id).toString()));
    }
    private void showMatchPicker(JSONObject o){
        JSONArray items=o.optJSONArray("items");
        boolean archive="HISTORICAL".equals(o.optString("scope")), next=!o.isNull("next_offset")&&o.has("next_offset");
        int n=items==null?0:items.length();
        android.app.AlertDialog.Builder picker=new android.app.AlertDialog.Builder(this)
            .setTitle(archive?"Архивные матчи · "+o.optInt("total"):"Сохранённые матчи")
            .setNegativeButton("Закрыть",null);
        if(n==0){picker.setMessage(archive?"По этому запросу матчей нет.":"Локальный календарь и журнал пока пусты.");
            if(archive)picker.setNeutralButton("Изменить поиск",(d,w)->matchCenterFilters());
        }else{
            String[] titles=new String[n+(next?1:0)];
            for(int i=0;i<n;i++)titles[i]=items.optJSONObject(i).optString("title");
            if(next)titles[n]="Следующие матчи…";
            picker.setItems(titles,(d,i)->{
                if(i==n)matchCenterIndex("archive",o.optString("league"),o.optString("season"),o.optString("query"),o.optInt("next_offset"));
                else matchCenterDetail(items.optJSONObject(i).optString("id"));
            });
        }
        picker.show();
    }
    private void showMatchCenter(JSONObject o){
        ScrollView sc=new ScrollView(this){
            @Override protected void onMeasure(int widthSpec,int heightSpec){
                int screenDp=getResources().getConfiguration().screenHeightDp;
                int cap=Math.max(dp(160),(int)(dp(screenDp)*0.72));
                int mode=View.MeasureSpec.getMode(heightSpec);
                if(mode!=View.MeasureSpec.UNSPECIFIED)cap=Math.min(cap,View.MeasureSpec.getSize(heightSpec));
                super.onMeasure(widthSpec,View.MeasureSpec.makeMeasureSpec(cap,View.MeasureSpec.AT_MOST));
            }
        };
        sc.setFillViewport(false);sc.setBackgroundColor(0xff101923);
        LinearLayout frame=new LinearLayout(this);frame.setOrientation(LinearLayout.VERTICAL);
        frame.setPadding(dp(14),dp(15),dp(14),dp(16));frame.addView(MatchCenter.render(this,o));sc.addView(frame);
        new android.app.AlertDialog.Builder(this).setView(sc).setPositiveButton("Закрыть",null).show();
    }
    private void show(JSONObject o){
        qualityPanel.setVisibility(View.GONE);card.setVisibility(View.VISIBLE);
        if("OFFLINE_SOURCE_AUDIT".equals(o.optString("view"))){
            card.setText(offlineSourceAudit(o));return;
        }
        if("QUALITY_CENTER".equals(o.optString("view"))){
            qualityPanel.removeAllViews();qualityPanel.addView(QualityCenter.render(this,o));
            card.setVisibility(View.GONE);qualityPanel.setVisibility(View.VISIBLE);return;
        }
        if("MATCH_CENTER_INDEX".equals(o.optString("view"))){showMatchPicker(o);return;}
        if("MATCH_CENTER".equals(o.optString("view"))){showMatchCenter(o);return;}
        if("HISTORICAL_LEAGUE_TABLE".equals(o.optString("status"))){card.setText(historicalTable(o));return;}
        if("HISTORICAL_CATALOG".equals(o.optString("status"))){card.setText(archiveCatalog(o));return;}
        if("GENESIS_RESEARCH_VIEW".equals(o.optString("view"))){
            card.setText(ResearchCards.render(o));
            return;
        }
        String code=o.optString("status","");
        String result=label(code);
        if(o.optJSONArray("local")!=null){
            result=journal(o.optJSONArray("local"));
            if(current==3)result+="\n\nПоследняя проверка\n"+worker(o.optJSONObject("worker"));
        }else if(o.has("network_configured")){
            JSONObject android=PollWorker.status(this);
            boolean scheduled=android.optBoolean("scheduled");
            result="Наблюдение: "+(o.optBoolean("network_configured")?"настроено":"выключено")+
                "\nФоновая задача: "+(scheduled?"запланирована Android":"не назначена")+
                "\nAndroid может отложить проверку; расписание не подтверждает запуск."+
                "\nВ очереди последней проверки: "+(o.isNull("pending_jobs")?"нет данных":o.optString("pending_jobs"))+
                "\n"+androidWorker(android)+"\n"+label(code)+
                "\n\nПоследняя обработка очереди\n"+worker(o.optJSONObject("last_poll"));
            JSONObject hr=o.optJSONObject("research_history");
            if(hr!=null&&"RESEARCH_HISTORY_READY".equals(hr.optString("status")))
                result+="\n\nИстория RESEARCH: "+hr.optInt("matches")+" матчей · "+hr.optInt("teams")+" команд";
            JSONObject rate=o.optJSONObject("provider_rate");
            if(rate!=null){
                if(rate.has("last_attempt_utc"))result+="\nПоследний запрос источника: "+deviceTime(rate.optString("last_attempt_utc"));
                if(rate.has("next_attempt_utc"))result+="\nСледующий запрос не раньше: "+deviceTime(rate.optString("next_attempt_utc"));
                if("RATE_CHECKPOINT_INVALID".equals(rate.optString("reason")))result+="\nСостояние интервала источника недоступно.";
                else if(rate.has("reason"))result+="\n"+cooldownReason(rate.optString("reason"));
                if(rate.has("network_diagnostic"))result+="\n"+networkReason(rate.optString("network_diagnostic"));
                if(rate.has("failure_count"))result+="\nСбоев подряд: "+rate.optInt("failure_count");
                if(rate.has("http_status"))result+=" · HTTP "+rate.optInt("http_status");
            }
        }else if(o.has("gate")||o.has("fixtures")||code.startsWith("OPENLIGA")){
            if(o.has("season"))result+="\nСезон "+o.optString("season")+" · тур "+o.optString("matchday","—");
            if(o.has("gate"))result+="\n"+label(o.optString("gate"));
            if(o.has("next_attempt_utc")){
                result+="\nСледующая попытка не раньше: "+deviceTime(o.optString("next_attempt_utc"));
                if(o.has("cooldown_reason"))result+="\n"+cooldownReason(o.optString("cooldown_reason"));
                if(o.has("network_diagnostic"))result+="\n"+networkReason(o.optString("network_diagnostic"));
                if(!o.isNull("http_status"))result+=" · HTTP "+o.optInt("http_status");
            }
            JSONObject src=o.optJSONObject("source");
            if(src!=null)result+="\nСнимок: "+deviceTime(src.optString("observed_utc"));
            JSONArray matches=o.optJSONArray("fixtures");
            JSONObject cards=o.optJSONObject("cards");
            if(cards!=null)result+="\n\n"+ResearchCards.render(cards);
            else if(matches!=null)for(int i=0;i<matches.length();i++){
                JSONObject m=matches.optJSONObject(i);if(m==null)continue;
                result+="\n\n"+fixture(m);
                JSONArray score=m.optJSONArray("observed_score");
                if(score!=null&&score.length()==2)result+="\n"+score.optInt(0)+":"+score.optInt(1)+" · без независимой сверки";
            }
        }else if(o.has("r0")||o.optJSONArray("models")!=null){
            result=(o.optBoolean("synthetic",true)?"СИНТЕТИКА":"Источники не аттестованы")+" · без калибровки\n";
            JSONObject match=o.optJSONObject("match");
            if(match==null&&sports!=null)try{match=new JSONObject(sports).optJSONObject("match");}catch(JSONException ignored){}
            result+=fixture(match);
            JSONArray models=o.optJSONArray("models");
            if(models!=null){
                result+="\nМатчей в выборке: "+o.optInt("cohort_size");
                JSONArray games=o.optJSONArray("team_games");
                if(games!=null&&games.length()==2)result+="\nУ хозяев: "+games.optInt(0)+" · у гостей: "+games.optInt(1);
                for(int i=0;i<models.length();i++){
                    JSONObject m=models.optJSONObject(i);if(m==null)continue;
                    JSONObject p=m.optJSONObject("outcomes");
                    result+="\n\n"+label(m.optString("model"))+"\n"+(p==null?label(m.optString("status")):probabilities(p));
                }
                JSONObject strategy=o.optJSONObject("strategy");
                JSONArray comparisons=strategy==null?null:strategy.optJSONArray("comparisons");
                if(comparisons!=null&&comparisons.length()>0){
                    result+="\n\nГлавный аналитик · разногласия с базовой моделью";
                    for(int i=0;i<comparisons.length();i++){
                        JSONObject c=comparisons.optJSONObject(i);if(c==null)continue;
                        result+="\n"+label(c.optString("model"))+": "+
                            (c.optBoolean("leader_changed")?"другой ведущий исход":"ведущий исход совпадает")+
                            String.format(Locale.ROOT," · расхождение вероятностей %.1f п. п.",
                                          100*c.optDouble("total_variation"));
                    }
                    result+="\nЭто сравнение, а не замена базовой модели.";
                }
            }else{
                JSONObject r=o.optJSONObject("r0"),f=r==null?null:r.optJSONObject("forecast");
                result+="\n\n"+(f==null?"Прогноз не сформирован: "+label(code):probabilities(f.optJSONObject("outcomes")));
                result+=council(o.optJSONObject("council"));
            }
        }else if(o.has("regulation_score")){
            result=(o.optBoolean("synthetic",true)?"СИНТЕТИКА":"Локальная оценка")+"\n"+fixture(o.optJSONObject("match"))+"\n"+scoreLine(o);
        }else if(o.has("outcomes"))result=worker(o);
        else if(o.opt("match") instanceof String)result+="\nМатч: "+o.optString("match");
        JSONObject research=o.optJSONObject("research");
        if(research!=null){
            result+="\n\nRESEARCH · один источник · не VERIFIED";
            String rs=research.optString("status");
            if(rs.equals("RESEARCH_JOURNAL"))result+="\nПрогнозы в отдельном журнале: "+research.optInt("recorded");
            else if(rs.equals("RESEARCH_PROCESSED"))result+="\nНовых прогнозов: "+research.optInt("new_forecasts")+" · оценено: "+research.optInt("new_scores");
            else if(rs.equals("RESEARCH_NO_RUN")||rs.equals("RESEARCH_NO_FRESH_OBSERVATION"))result+="\nНет свежих данных для расчёта";
            else result+="\nРасчёт остановлен: "+rs;
            JSONObject stats=research.optJSONObject("research_stats");
            if(stats!=null)result+="\nОценено без независимой сверки: "+stats.optInt("scored");
            JSONArray recent=research.optJSONArray("recent");
            if(recent!=null)for(int i=0;i<recent.length();i++){
                JSONObject entry=recent.optJSONObject(i);
                if(entry!=null)result+="\n"+fixture(entry.optJSONObject("match"))+" · "+probabilities(entry.optJSONObject("outcomes"))+"\nЗафиксирован: "+deviceTime(entry.optString("recorded_at"));
            }
        }
        card.setText(result.isEmpty()?"Нет данных. Подробности в Лаборатории.":result);
    }
}
