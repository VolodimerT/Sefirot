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
        core(page,o,archive);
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
            JSONObject risk=score.optJSONObject("risk");
            if(archive&&risk!=null&&"PAPER_SCORE_GRID".equals(risk.optString("scope"))
                    &&Boolean.TRUE.equals(risk.opt("model_dispersion_only"))){
                JSONObject t=risk.optJSONObject("total_goals");
                if(t!=null){
                    int low=count(t,"q10"), middle=count(t,"median"), high=count(t,"q90");
                    if(low>=0&&low<=middle&&middle<=high&&high<=100){
                        line(events,"Медиана голов: "+middle+" · 10-й–90-й перцентили: "+low+"–"+high,14,true,INK);
                        line(events,"Разброс по модели, не доверительный интервал и не xG.",13,false,MUTED);
                    }
                }
            }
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
        if(archive)archiveCoverage(page,o.optJSONObject("archive_coverage"),m);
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
    private static void archiveCoverage(LinearLayout page, JSONObject coverage, JSONObject match) {
        if(coverage==null||!"ARCHIVE_COVERAGE_AUDIT".equals(coverage.optString("scope"))
                ||!Boolean.FALSE.equals(coverage.opt("live_admission")))return;
        LinearLayout p=section(page,"Покрытие команд в архиве");
        line(p,"На дату отсечения "+coverage.optString("cutoff")+". Не показывает актуальность текущего сезона.",14,false,MUTED);
        for(String side:new String[]{"home","away"}){
            line(p,match.optString(side+"_name"),15,true,INK);
            JSONObject t=coverage.optJSONObject(side);
            if(t==null||!"EXACT_ARCHIVE_ID".equals(t.optString("status"))){
                line(p,"До отсечения в архиве нет истории с этим ID команды.",14,false,MUTED);continue;
            }
            line(p,"Матчей в окне: "+t.optInt("window_matches")+" · Последний: "+t.optString("last_match")
                    +" (дней до отсечения: "+t.optInt("age_days")+")",14,false,MUTED);
            JSONArray flags=t.optJSONArray("flags");
            if(flags!=null)for(int i=0;i<flags.length();i++){
                if("INSUFFICIENT_HISTORY".equals(flags.optString(i)))line(p,"Недостаточно матчей для расчёта.",14,false,MUTED);
                if("STALE_HISTORY".equals(flags.optString(i)))line(p,"В архиве давно не было матчей команды.",14,false,MUTED);
            }
        }
        line(p,"Возраст архива справочный и не меняет модель или VERIFIED.",13,false,MUTED);
    }
    /** Presentation only: a role sharing a group is not another independent source. */
    private static void core(LinearLayout page, JSONObject report, boolean archive) {
        JSONObject c=report.optJSONObject("core");
        if(c==null)return;
        LinearLayout p=section(page,"Основания расчёта");
        if(!Boolean.FALSE.equals(c.opt("model_changed"))){
            line(p,"Состояние модели не подтверждено; детали ядра не показаны.",14,false,MUTED);
            return;
        }
        line(p,archive?"Архивная ретроспектива · не предматчевый прогноз":
                       "Локальное исследование · не VERIFIED",14,true,MINT);
        String status=c.optString("status","");
        if("ABSTAIN".equals(status))line(p,"Расчёт не выполнен · воздержание",14,true,MINT);
        String basis=plain(c.opt("basis_text"),160);
        if(basis.isEmpty())basis=basisLabel(c.optString("basis",""));
        line(p,basis.isEmpty()?"Основа расчёта не указана.":basis,14,false,INK);
        int n=count(c,"history_count"), independent=count(c,"independent_corroborations");
        if(n>=0)line(p,"История в расчёте: "+n+" матчей",14,false,MUTED);
        double gap=number(c,"leader_gap_pp");
        if(!"ABSTAIN".equals(status)&&gap>=0&&gap<=100)
            line(p,String.format(new java.util.Locale("ru"),"Разрыв между двумя ведущими исходами: %.1f п.п.",gap),14,false,MUTED);
        line(p,independent<0?"Число независимых подтверждений не установлено.":
            independent==0?"Независимых подтверждений нет.":"Независимых подтверждений: "+independent,14,true,MINT);
        LinearLayout details=stack(page.getContext());
        JSONArray groups=c.optJSONArray("evidence_groups");
        boolean any=false;
        if(groups!=null)for(int i=0;i<Math.min(groups.length(),12);i++){
            JSONObject g=groups.optJSONObject(i);if(g==null)continue;
            String label=plain(g.opt("label"),96);if(label.isEmpty())continue;
            Object predictive=g.opt("predictive");
            String kind=Boolean.TRUE.equals(predictive)?"прогнозная основа":
                        Boolean.FALSE.equals(predictive)?"справочно, без изменения прогноза":"роль источника не указана";
            JSONArray roles=g.optJSONArray("roles");int k=roles!=null?roleCount(roles):count(g,"count");
            line(details,label+" · "+kind,14,true,INK);
            if(k>0)line(details,"Заключений модулей в этой группе: "+k,13,false,MUTED);
            any=true;
        }
        if(!any)line(details,"Подтверждённые группы данных для карточки не перечислены.",14,false,MUTED);
        else line(details,"Модули одной группы опираются на общие данные. Их заключения не считаются отдельными подтверждениями.",13,false,MUTED);
        JSONArray limits=c.optJSONArray("limitations"),outer=report.optJSONArray("limitations");
        java.util.LinkedHashSet<String> seen=new java.util.LinkedHashSet<>();
        if(outer!=null)for(int i=0;i<Math.min(outer.length(),12);i++){
            String x=plain(outer.opt(i),220);if(!x.isEmpty())seen.add(x);
        }
        if(limits!=null)for(int i=0;i<Math.min(limits.length(),12);i++){
            String x=plain(limits.opt(i),220);if(!x.isEmpty()&&seen.add(x))line(details,"• "+x,13,false,MUTED);
        }
        if(details.getChildCount()>0){
            Button toggle=new Button(page.getContext());toggle.setAllCaps(false);
            String open="Показать группы данных и оговорки", close="Скрыть группы данных и оговорки";
            toggle.setText(open);
            details.setVisibility(View.GONE);
            p.addView(toggle);p.addView(details);
            toggle.setOnClickListener(v->{
                boolean expand=details.getVisibility()!=View.VISIBLE;
                details.setVisibility(expand?View.VISIBLE:View.GONE);
                toggle.setText(expand?close:open);
            });
        }
        line(p,"Рабочая модель не изменена.",13,false,MUTED);
    }
    private static String basisLabel(String raw){
        switch(raw){
            case "ARCHIVE_DATE_PROXY":case "ARCHIVE_REPLAY":case "ARCHIVE_RETROSPECTIVE":case "ARCHIVE_CUTOFF":
                return "Архивные матчи с ограничением по дате.";
            case "FROZEN_LOCAL_RECORD":case "RESEARCH":case "SEALED_RESEARCH":case "SEALED_BASELINE":case "LOCAL_SEALED_RESEARCH":
                return "Сохранённая исследовательская запись.";
            case "NO_ADMITTED_PREDICTION":case "NO_FORECAST":case "NO_ADMISSIBLE_FORECAST":case "ABSTAIN":
                return "Недостаточно допустимых данных для расчёта.";
            default:
                String s=plain(raw,160);
                return s.matches(".*[А-Яа-яЁё].*")?s:"";
        }
    }
    private static String plain(Object raw,int max){
        if(!(raw instanceof String))return "";
        String s=((String)raw).replaceAll("[\\p{Cc}\\p{Cf}]", " ").trim();
        return s.length()<=max?s:s.substring(0,max-1)+"…";
    }
    private static int roleCount(JSONArray a){
        java.util.HashSet<String> roles=new java.util.HashSet<>();
        for(int i=0;i<Math.min(a.length(),24);i++){
            Object x=a.opt(i);
            String id=plain(x instanceof JSONObject?((JSONObject)x).opt("id"):x,64);
            if(!id.isEmpty())roles.add(id);
        }
        return roles.size();
    }
    private static int count(JSONObject o,String key){
        double n=number(o,key);
        return n>=0&&n<=Integer.MAX_VALUE&&n==Math.rint(n)?(int)n:-1;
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
