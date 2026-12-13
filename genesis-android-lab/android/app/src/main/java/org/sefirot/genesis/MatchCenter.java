package org.sefirot.genesis;
import android.content.Context;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.view.View;
import android.widget.*;
import org.json.*;
import java.util.Locale;

final class MatchCenter {
    private static final Locale RU=new Locale("ru");
    private static final int INK=0xffe9f2fc, MUTED=0xffb8cadc, MINT=0xff71e7c8;
    private MatchCenter(){}
    static LinearLayout render(Context c, JSONObject o){
        JSONObject m=o.optJSONObject("match"), meta=o.optJSONObject("provenance");
        LinearLayout page=stack(c);
        String scope=meta.optString("scope");
        boolean archive="ARCHIVE_REPLAY".equals(scope);
        line(page,m.optString("home_name")+" — "+m.optString("away_name"),22,true,INK);
        line(page,archive?"Архивный анализ · не предматчевый прогноз":"RESEARCH · один источник · не VERIFIED",14,true,MINT);
        line(page,m.has("date")?m.optString("date"):ResearchCards.time(m.optString("kickoff")),14,false,MUTED);
        JSONArray actual=o.optJSONArray("archived_score");
        if(actual!=null&&actual.length()==2)line(page,"Итог в архиве: "+actual.optInt(0)+":"+actual.optInt(1),14,false,MUTED);
        LinearLayout result=section(page,"Исходы · 1X2");
        JSONObject p=o.optJSONObject("outcomes");
        double h=number(p,"HOME"), d=number(p,"DRAW"), a=number(p,"AWAY");
        if(prob(h)&&prob(d)&&prob(a)&&Math.abs(h+d+a-1)<0.0001) {
            bar(result,"Победа хозяев",h);bar(result,"Ничья",d);bar(result,"Победа гостей",a);
        }else line(result,"Нет допустимого расчёта",14,false,MUTED);
        JSONObject score=o.optJSONObject("score_model");
        LinearLayout events=section(page,"Модель счёта");
        if(score!=null){
            line(events,score.optString("name",""),14,false,MUTED);
            JSONObject goals=score.optJSONObject("expected_goals");
            double gh=number(goals,"home"),ga=number(goals,"away");
            if(gh>=0&&ga>=0)line(events,String.format(RU,"Ожидаемые голы: %.2f : %.2f",gh,ga),17,true,INK);
            bar(events,"Обе забьют",number(score,"both_teams_score"));bar(events,"Больше 2,5 гола",number(score,"over_2_5"));
            JSONArray scores=score.optJSONArray("score_scenarios");
            if(scores!=null)for(int i=0;i<Math.min(5,scores.length());i++){
                JSONObject s=scores.optJSONObject(i);if(s!=null)bar(events,s.optInt("home")+":"+s.optInt("away"),number(s,"probability"));
            }
        }else line(events,"Распределение счёта недоступно для этой записи",14,false,MUTED);
        if(archive&&score!=null&&score.optJSONObject("paper")!=null){
            JSONObject paper=score.optJSONObject("paper");
            LinearLayout market=section(page,"Сценарии голевых рынков · PAPER");
            JSONObject dc=paper.optJSONObject("double_chance");
            for(String k:new String[]{"1X","X2","12"})bar(market,k,number(dc,k));
            JSONObject dnb=paper.optJSONObject("draw_no_bet");
            if(dnb!=null&&dnb.optJSONObject("HOME")!=null){
                JSONObject b=dnb.optJSONObject("HOME");
                line(market,"Хозяева, DNB: проход "+pc(number(b,"WIN"))+" · возврат "+pc(number(b,"PUSH"))+" · проигрыш "+pc(number(b,"LOSS")),14,false,MUTED);
            }
            JSONObject clean=paper.optJSONObject("clean_sheet");
            line(market,"Не пропустят: хозяева "+pc(number(clean,"HOME"))+" · гости "+pc(number(clean,"AWAY")),14,false,MUTED);
            JSONObject euro=paper.optJSONObject("european_handicap");
            if(euro!=null&&euro.optJSONObject("-1")!=null){
                JSONObject e=euro.optJSONObject("-1");
                line(market,"Европейская фора −1: 1 "+pc(number(e,"HOME"))+" · X "+pc(number(e,"DRAW"))+" · 2 "+pc(number(e,"AWAY")),14,false,MUTED);
            }
            JSONObject asian=paper.optJSONObject("asian_handicap");
            if(asian!=null&&asian.optJSONObject("HOME")!=null){
                JSONObject f=asian.optJSONObject("HOME").optJSONObject("-3");
                line(market,"Азиатская фора хозяев −0,75",15,true,INK);
                for(String[] k:new String[][]{{"WIN","Полный выигрыш"},{"HALF_WIN","Половина выигрыша"},{"PUSH","Возврат"},{"HALF_LOSS","Половина проигрыша"},{"LOSS","Полный проигрыш"}})
                    line(market,k[1]+" · "+pc(number(f,k[0])),14,false,MUTED);
            }
            line(market,"Модельные вероятности архива. Без котировок и оценки EV.",13,false,MUTED);
        }
        LinearLayout profiles=section(page,"Команды и история встреч");
        JSONObject w=o.optJSONObject("archive_context");
        if(w!=null){
            team(profiles,m.optString("home_name"),w.optJSONObject("home"));
            team(profiles,m.optString("away_name"),w.optJSONObject("away"));
            JSONArray meetings=w.optJSONArray("meetings");
            if(meetings!=null){
                line(profiles,"Очные встречи в доступной истории: "+meetings.length(),15,true,INK);
                for(int z=0;z<Math.min(5,meetings.length());z++){
                    JSONObject r=meetings.optJSONObject(z);if(r!=null)line(profiles,r.optString("date")+" · "+r.optString("home_name")+" "+r.optInt("home")+":"+r.optInt("away")+" "+r.optString("away_name"),13,false,MUTED);
                }
            }
        }else line(profiles,"Для этой записи нет профилей с подтверждённой идентификацией и отсечкой",14,false,MUTED);
        LinearLayout council=section(page,"Совет, тактика и риски");
        JSONObject s=o.optJSONObject("strategy");
        if(s!=null){
            String msg=s.optString("conclusion",s.optString("text",""));if(!msg.isEmpty())line(council,msg,15,false,INK);
            if(s.has("independent_corroborations"))line(council,"Независимых подтверждений: "+s.optInt("independent_corroborations"),14,true,MINT);
            JSONArray roles=s.optJSONArray("roles");
            if(roles!=null)for(int i=0;i<Math.min(12,roles.length());i++){
                JSONObject r=roles.optJSONObject(i);if(r!=null)line(council,r.optString("label",r.optString("id"))+" · "+("EVIDENCE".equals(r.optString("status"))?"данные есть":"воздержание"),13,false,MUTED);
            }
        }else line(council,"Нет сохранённого заключения Совета",14,false,MUTED);
        LinearLayout data=section(page,"Источник и ограничения");
        line(data,meta.optString("source","Источник не указан"),15,true,INK);
        String cut=meta.optString("cutoff");if(!cut.isEmpty())line(data,"Отсечка: "+(archive?cut:ResearchCards.time(cut)),14,false,MUTED);
        if(meta.has("history_count"))line(data,"Матчей в отобранной истории: "+meta.optInt("history_count"),14,false,MUTED);
        JSONArray limits=o.optJSONArray("limitations");if(limits!=null)for(int i=0;i<Math.min(12,limits.length());i++)
            line(data,"• "+limits.optString(i),14,false,MUTED);
        return page;
    }
    private static void team(LinearLayout p,String name,JSONObject t){
        if(t==null)return;line(p,name,16,true,INK);
        for(String[] x:new String[][]{{"Всего","total"},{"Дома","home"},{"В гостях","away"}}){
            JSONArray v=t.optJSONArray(x[1]);if(v!=null&&v.length()==6)
                line(p,x[0]+": "+v.optInt(0)+" игр · "+v.optInt(1)+"–"+v.optInt(2)+"–"+v.optInt(3)+" · "+v.optInt(4)+":"+v.optInt(5),14,false,MUTED);
        }
        JSONArray recent=t.optJSONArray("recent");if(recent!=null&&recent.length()>0){
            StringBuilder b=new StringBuilder("Последние:");for(int i=0;i<Math.min(5,recent.length());i++){
                JSONObject r=recent.optJSONObject(i);if(r!=null)b.append("\n").append(r.optString("date")).append(" · ").append(r.optString("opponent")).append("  ").append(r.optInt("gf")).append(":").append(r.optInt("ga"));
            } line(p,b.toString(),13,false,MUTED);
        }
    }
    private static double number(JSONObject o,String k){
        Object ob=o==null?null:o.opt(k);return ob instanceof Number?((Number)ob).doubleValue():Double.NaN;
    }
    private static String pc(double v){return prob(v)?String.format(RU,"%.1f%%",100*v):"—";}
    private static boolean prob(double v){return v>=0&&v<=1;}
    private static LinearLayout stack(Context c){LinearLayout l=new LinearLayout(c);l.setOrientation(LinearLayout.VERTICAL);return l;}
    private static int dp(Context c,int n){return Math.round(n*c.getResources().getDisplayMetrics().density);}
    private static GradientDrawable bg(Context c,int color){GradientDrawable d=new GradientDrawable();d.setColor(color);d.setCornerRadius(dp(c,10));return d;}
    private static LinearLayout section(LinearLayout parent,String title){
        Context c=parent.getContext();LinearLayout l=stack(c);LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,-2);
        p.topMargin=dp(c,10);parent.addView(l,p);l.setBackground(bg(c,0xff203549));int n=dp(c,12);l.setPadding(n,n,n,n);
        line(l,title,17,true,MINT);return l;
    }
    private static void line(LinearLayout p,String txt,int size,boolean bold,int color){
        Context c=p.getContext();TextView t=new TextView(c);t.setText(txt);t.setTextSize(size);t.setTextColor(color);
        t.setPadding(0,dp(c,3),0,dp(c,3));if(bold){t.setTypeface(Typeface.DEFAULT,Typeface.BOLD);if(android.os.Build.VERSION.SDK_INT>=28)t.setAccessibilityHeading(true);}
        p.addView(t);
    }
    private static void bar(LinearLayout p,String label,double x){
        if(!prob(x))return;Context c=p.getContext();line(p,String.format(RU,"%s · %.1f%%",label,x*100),15,false,INK);
        LinearLayout track=new LinearLayout(c);track.setBackground(bg(c,0xff3d566f));p.addView(track,new LinearLayout.LayoutParams(-1,dp(c,6)));
        track.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS);
        if(x>0){View f=new View(c);f.setBackground(bg(c,MINT));track.addView(f,new LinearLayout.LayoutParams(0,-1,(float)x));}
        if(x<1)track.addView(new View(c),new LinearLayout.LayoutParams(0,-1,(float)(1-x)));
    }
}
