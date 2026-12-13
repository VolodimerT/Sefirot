package org.sefirot.genesis;
import android.content.Context;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.view.View;
import android.widget.*;
import org.json.*;
import java.util.Locale;

/** Separate read-only metric views: retrospective, Research, local verified receipts. */
final class QualityCenter {
    private static final Locale RU=new Locale("ru");
    private static final String[] KEY={"ALL","en.1","de.1","es.1","it.1","fr.1"};
    private static final String[] LEAGUE={"Все лиги","АПЛ","Бундеслига","Ла Лига","Серия А","Лига 1"};
    private QualityCenter(){}
    static LinearLayout render(Context c,JSONObject o){
        LinearLayout root=column(c);
        line(root,"Качество прогнозов",23,true);
        line(root,"Ошибка вероятностей и доля угаданных исходов измеряют разное. Данные разных контуров не смешиваются.",14,false);
        channel(panel(root,"Предматчевый RESEARCH · один источник"),o.optJSONObject("research"),true);
        channel(panel(root,"VERIFIED · локальные квитанции"),o.optJSONObject("verified"),false);
        LinearLayout box=panel(root,"Ретротест пяти лиг");
        JSONObject archive=o.optJSONObject("archive");
        if(archive==null){line(box,"Архив не прошёл проверку целостности.",15,false);return root;}
        line(box,"1 681 общий матч · "+archive.optString("first")+" — "+archive.optString("last"),15,true);
        line(box,"Уже использованная историческая выборка. Не доказательство для замены модели.",14,false);
        JSONObject groups=archive.optJSONObject("groups");
        if(groups==null)return root;
        Spinner league=new Spinner(c);league.setContentDescription("Лига ретротеста");
        league.setAdapter(new ArrayAdapter<String>(c,android.R.layout.simple_spinner_dropdown_item,LEAGUE));box.addView(league);
        LinearLayout rows=column(c);box.addView(rows);
        league.setOnItemSelectedListener(new AdapterView.OnItemSelectedListener(){
            public void onNothingSelected(AdapterView<?> p){}
            public void onItemSelected(AdapterView<?> p,View v,int idx,long id){
                rows.removeAllViews();JSONArray a=groups.optJSONArray(KEY[idx]);if(a==null)return;
                String[] labels=new String[a.length()];
                for(int i=0;i<a.length();i++){
                    JSONObject r=a.optJSONObject(i);labels[i]=r.optString("name");
                    line(rows,labels[i]+" · Log Loss "+fmt(r,"log_loss")+" · 1X2 "+pc(r,"top1_accuracy"),14,false);
                }
                Spinner model=new Spinner(c);model.setContentDescription("Модель для графика");
                model.setAdapter(new ArrayAdapter<String>(c,android.R.layout.simple_spinner_dropdown_item,labels));rows.addView(model);
                LinearLayout graph=column(c);rows.addView(graph);
                model.setOnItemSelectedListener(new AdapterView.OnItemSelectedListener(){
                    public void onNothingSelected(AdapterView<?> p){}
                    public void onItemSelected(AdapterView<?> p,View v,int j,long id){graph.removeAllViews();metrics(graph,a.optJSONObject(j),true);}
                });
            }
        });
        return root;
    }
    private static void channel(LinearLayout p,JSONObject c,boolean research){
        if(c==null){line(p,"Нет данных.",14,false);return;}
        String s=c.optString("status");
        if("LIMIT".equals(s)||"LOCAL_EVIDENCE_UNAVAILABLE".equals(s)){
            line(p,"Сводка недоступна: превышен лимит или не прошла проверка источника записи.",15,false);return;
        }
        String count="Предматчевых записей: "+c.optInt("recorded");
        if(research)count+=" · отклонено: "+c.optInt("rejected")+" · ожидание: "+c.optInt("pending");
        else count+=" · исключено синтетических: "+c.optInt("synthetic_excluded");
        line(p,count,15,true);metrics(p,c.optJSONObject("metrics"),false);
    }
    private static void metrics(LinearLayout p,JSONObject m,boolean graph){
        if(m==null||m.optInt("n")==0){line(p,"Оценённых матчей пока нет.",14,false);return;}
        line(p,"Оценено: "+m.optInt("n")+" · Brier "+fmt(m,"brier")+" · Log Loss "+fmt(m,"log_loss")+" · RPS "+fmt(m,"rps"),15,true);
        line(p,"Угадан наиболее вероятный исход: "+pc(m,"top1_accuracy")+" (n="+m.optInt("top1_n")+") · равенство максимумов: "+m.optInt("tie_n"),14,false);
        line(p,"Средняя максимальная вероятность: "+pc(m,"mean_confidence")+" · ECE: "+pc(m,"ece"),14,false);
        if("SMALL_SAMPLE".equals(m.optString("status")))line(p,"Малая выборка. График калибровки скрыт (нужно не менее 30 ответов без равенства максимумов).",14,false);
        JSONArray bs=m.optJSONArray("bins");
        if(graph&&bs!=null&&bs.length()>0){
            line(p,"Калибровка: зелёная полоса — средняя вероятность; синяя — фактическая точность",14,true);
            for(int i=0;i<bs.length();i++){
                JSONObject b=bs.optJSONObject(i);int k=b.optInt("bin");
                line(p,k*10+"–"+(k+1)*10+"% · n="+b.optInt("n")+" · "+pc(b,"confidence")+" / "+pc(b,"accuracy"),13,false);
                bar(p,b.optDouble("confidence"),0xff6de4c5);bar(p,b.optDouble("accuracy"),0xff7eafff);
            }
        }
        JSONArray windows=m.optJSONArray("windows");
        if(windows!=null&&windows.length()>0){
            line(p,"Последние блоки по 30 оценкам",14,true);
            for(int i=Math.max(0,windows.length()-4);i<windows.length();i++){
                JSONObject w=windows.optJSONObject(i);line(p,w.optString("until")+" · Log Loss "+fmt(w,"log_loss"),13,false);
            }
        }
    }
    private static String fmt(JSONObject o,String key){return o.isNull(key)?"—":String.format(RU,"%.4f",o.optDouble(key));}
    private static String pc(JSONObject o,String key){return o.isNull(key)?"—":String.format(RU,"%.1f%%",100*o.optDouble(key));}
    private static int dp(Context c,int x){return Math.round(x*c.getResources().getDisplayMetrics().density);}
    private static LinearLayout column(Context c){LinearLayout l=new LinearLayout(c);l.setOrientation(LinearLayout.VERTICAL);return l;}
    private static void line(LinearLayout p,String text,int size,boolean bold){
        Context c=p.getContext();TextView t=new TextView(c);t.setText(text);t.setTextColor(bold?0xffc5fff0:0xffe9f2fc);
        t.setTextSize(size);t.setPadding(0,dp(c,4),0,dp(c,4));if(bold)t.setTypeface(Typeface.DEFAULT,Typeface.BOLD);p.addView(t);
    }
    private static LinearLayout panel(LinearLayout p,String title){
        Context c=p.getContext();LinearLayout l=column(c);LinearLayout.LayoutParams pos=new LinearLayout.LayoutParams(-1,-2);pos.topMargin=dp(c,10);
        GradientDrawable d=new GradientDrawable();d.setColor(0xff203549);d.setCornerRadius(dp(c,10));l.setBackground(d);
        int pad=dp(c,12);l.setPadding(pad,pad,pad,pad);p.addView(l,pos);line(l,title,17,true);return l;
    }
    private static void bar(LinearLayout p,double v,int color){
        if(!(v>=0&&v<=1))return;Context c=p.getContext();LinearLayout track=new LinearLayout(c);track.setBackgroundColor(0xff3d566f);
        p.addView(track,new LinearLayout.LayoutParams(-1,dp(c,4)));track.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS);
        if(v>0){View x=new View(c);x.setBackgroundColor(color);track.addView(x,new LinearLayout.LayoutParams(0,-1,(float)v));}
        if(v<1)track.addView(new View(c),new LinearLayout.LayoutParams(0,-1,(float)(1-v)));
    }
}
