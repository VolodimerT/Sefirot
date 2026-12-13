package org.sefirot.genesis;

import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;
import java.util.TimeZone;
import org.json.JSONArray;
import org.json.JSONObject;

/** Formats existing, evidence-bound local records. Empty and gated values remain explicit. */
final class ResearchCards {
    private static final Locale RU=new Locale("ru");
    private ResearchCards(){}
    static String time(String input){
        if(input==null||input.isEmpty())return "не зафиксировано";
        try{
            String utc=input.endsWith("+00:00")?input.substring(0,input.length()-6)+"Z":input;
            if(!utc.matches("[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\\.[0-9]{1,9})?Z"))
                return input;
            SimpleDateFormat reader=new SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss'Z'",Locale.ROOT);
            reader.setLenient(false);
            reader.setTimeZone(TimeZone.getTimeZone("UTC"));
            Date when=reader.parse(utc.substring(0,19)+"Z");
            SimpleDateFormat human=new SimpleDateFormat("dd.MM.yyyy HH:mm z",RU);
            human.setTimeZone(TimeZone.getDefault());
            return human.format(when);
        }catch(Exception ignored){return input;}
    }
    static String epoch(long ms){
        if(ms<=0)return "не зафиксировано";
        SimpleDateFormat human=new SimpleDateFormat("dd.MM.yyyy HH:mm z",RU);
        human.setTimeZone(TimeZone.getDefault());
        return human.format(new Date(ms));
    }
    static String pair(JSONObject match){
        if(match==null)return "Матч не определён";
        return match.optString("home_name","Команда "+match.optString("home"))+" — "+
               match.optString("away_name","Команда "+match.optString("away"));
    }
    static String probs(JSONObject p){
        if(p==null||p.isNull("HOME")||p.isNull("DRAW")||p.isNull("AWAY"))return "Расчёта нет";
        return String.format(RU,"Победа хозяев %.1f%% · ничья %.1f%% · победа гостей %.1f%%",
            p.optDouble("HOME")*100,p.optDouble("DRAW")*100,p.optDouble("AWAY")*100);
    }
    private static String score(JSONArray a){
        return a!=null&&a.length()==2?a.optInt(0)+":"+a.optInt(1):"нет";
    }
    private static String errors(JSONObject row){
        if(row==null||row.isNull("brier")||row.isNull("log_loss"))return "Недостаточно оценок";
        return String.format(RU,"Brier %.3f · Log Loss %.3f",row.optDouble("brier"),row.optDouble("log_loss"));
    }
    private static String table(JSONObject row){
        if(row==null||row.optInt("matches")==0)return "Нет наблюдений";
        return "Матчей: "+row.optInt("matches")+" · В–Н–П: "+row.optInt("wins")+"–"+row.optInt("draws")+
            "–"+row.optInt("losses")+" · голы: "+row.optInt("goals_for")+":"+row.optInt("goals_against");
    }
    private static String scheduleState(String code){
        switch(code){
            case "SCHEDULED":return "По расписанию";
            case "KICKOFF_PASSED":return "Время начала прошло; результата нет";
            case "FINISHED_SINGLE_SOURCE":return "Итог из OpenLigaDB, без независимой сверки";
            default:return "Подтверждённого счёта нет";
        }
    }
    private static String summary(JSONObject o){
        JSONObject r=o.optJSONObject("research"),v=o.optJSONObject("verified");
        JSONObject s=r==null?null:r.optJSONObject("stats");
        String a=r==null||r.isNull("recorded")?"Журнал недоступен":"Прогнозов: "+r.optInt("recorded")+
                  " · оценено: "+(s==null?0:s.optInt("scored"))+"\n"+errors(s);
        String b=v==null?"Журнал недоступен":"Предматчевых записей: "+v.optInt("recorded")+
                  " · оценено по двум источникам: "+v.optInt("scored")+"\n"+errors(v);
        return "RESEARCH · один источник\n"+a+
               "\n\nVERIFIED · отдельный журнал\n"+b+
               "\nДля допуска нужна независимая сверка. Оценки VERIFIED и RESEARCH не объединяются."+
               (v==null?"":"\nСинтетические записи не входят в метрики: "+v.optInt("synthetic"));
    }
    private static String modules(JSONObject row,boolean detailed){
        JSONObject intelligence=row.optJSONObject("intelligence");
        if(intelligence==null)return "\nРасширенный анализ недоступен в этой записи.";
        JSONObject match=row.optJSONObject("match");
        JSONObject memo=intelligence.optJSONObject("memory");
        StringBuilder text=new StringBuilder();
        if(memo!=null){
            text.append("\nПамять команд");
            for(String side:new String[]{"home","away"}){
                JSONObject entry=memo.optJSONObject(side);
                if(entry!=null)text.append("\n").append(match.optString(side+"_name")).append(": ")
                                    .append(table(entry.optJSONObject("overall")));
            }
        }
        JSONObject sim=intelligence.optJSONObject("simulator");
        if(sim!=null&&"SCENARIO_ONLY".equals(sim.optString("status"))){
            text.append("\nСимулятор: вероятностные сценарии базовой модели, без калибровки");
            JSONObject exact=sim.optJSONObject("exact");
            if(exact!=null&&!exact.isNull("SCORELESS_FT"))
                text.append(String.format(RU," · сценарий 0:0 %.1f%%",100*exact.optDouble("SCORELESS_FT")));
        }
        JSONObject tactical=intelligence.optJSONObject("tactical");
        if(tactical!=null)text.append("\nТактика: ").append("NO_ADMITTED_EVENT_OR_LINEUP_DATA".equals(tactical.optString("reason"))?
            "недостаточно допущенных событий и составов":"оценка недоступна");
        if(!detailed)return text.toString();
        if(intelligence.optJSONObject("diagnostics")!=null)text.append("\nДиагностика: ждёт сопоставимую выборку");
        if(intelligence.optJSONObject("adaptive")!=null)text.append("\nОбучение: модель не обновлена, нет независимой проверочной выборки");
        return text.toString();
    }
    private static void analysisCard(StringBuilder out,JSONObject rec,boolean detailed){
        if(rec==null)return;
        out.append("\n\n").append(pair(rec.optJSONObject("match")))
           .append("\nRESEARCH · зафиксирован: ").append(time(rec.optString("recorded_at")))
           .append("\n").append(probs(rec.optJSONObject("probabilities")));
        JSONObject finalScore=rec.optJSONObject("score");
        if(finalScore!=null)out.append("\nИтог ").append(score(finalScore.optJSONArray("goals")))
            .append(" · без независимой сверки · ").append(errors(finalScore));
        else out.append("\nИтоговая оценка не записана");
        out.append(modules(rec,detailed));
        JSONObject strategy=rec.optJSONObject("strategic");
        if(detailed&&strategy!=null){
            out.append("\nГлавный аналитик · ").append(strategy.optInt("roles_with_evidence"))
               .append(" из 12 ролей дали наблюдение или расчёт.");
            if(strategy.optDouble("leader_gap",1)<0.10)
                out.append(" Два ведущих исхода разделяют менее 10 п. п.; это не оценка уверенности.");
            out.append("\nРазногласие моделей не оценивалось: нет сопоставимого расчёта.");
            out.append("\nАрхивные составы, игровой стиль и события не подставляются в новый прогноз.");
        }
    }
    static String render(JSONObject o){
        String section=o.optString("section");
        JSONObject cal=o.optJSONObject("calendar"), research=o.optJSONObject("research");
        if("home".equals(section)||"stats".equals(section))
            return summary(o)+(section.equals("stats")?"\n\nМеньшая ошибка не доказывает превосходство модели.":"");
        StringBuilder out=new StringBuilder();
        if("matches".equals(section)){
            JSONArray list=cal==null?null:cal.optJSONArray("fixtures");
            if(list==null||list.length()==0){
                out.append(cal!=null&&"OPENLIGA_WATCH_DISABLED".equals(cal.optString("status"))?
                    "Наблюдение за OpenLigaDB выключено. Включите наблюдение, чтобы загрузить календарь.":
                    "Свежего снимка календаря нет.");
                JSONArray archive=o.optJSONArray("archive");
                if(archive!=null&&archive.length()>0){
                    out.append("\n\nПоследние матчи из локального архива OpenLigaDB. Это не свежий календарь и не прогнозы.");
                    for(int k=0;k<archive.length();k++){
                        JSONObject row=archive.optJSONObject(k);if(row==null)continue;
                        JSONObject match=row.optJSONObject("match");
                        out.append("\n\n").append(pair(match)).append(" · ").append(score(row.optJSONArray("score")))
                           .append("\n").append(time(match==null?"":match.optString("kickoff")));
                    }
                }
                return out.toString();
            }
            boolean stale="STALE_ROUND".equals(cal.optString("status"));
            out.append(stale?"Архивный снимок · Бундеслига · тур ":"Календарь · Бундеслига · тур ")
               .append(cal.optInt("matchday"))
               .append("\nСнимок OpenLigaDB: ").append(time(cal.optString("observed_at")));
            if(stale)out.append("\nСнимок устарел. Матчи и результаты могли измениться.");
            for(int k=0;k<list.length();k++){
                JSONObject row=list.optJSONObject(k);if(row==null)continue;
                JSONObject match=row.optJSONObject("match");
                out.append("\n\n").append(pair(match)).append("\n").append(time(match==null?"":match.optString("kickoff")))
                   .append("\n").append(scheduleState(row.optString("status")));
                if(row.has("score"))out.append(" · ").append(score(row.optJSONArray("score")));
                JSONObject rec=row.optJSONObject("research");
                if(rec!=null)out.append("\nRESEARCH · ").append(probs(rec.optJSONObject("probabilities")))
                                .append("\nЗафиксирован: ").append(time(rec.optString("recorded_at")));
                else out.append("\nОтдельный прогноз RESEARCH не записан");
            }
            return out.toString();
        }
        if("memory".equals(section)){
            JSONArray teams=o.optJSONArray("teams");
            if(teams==null)return "Память недоступна; данные не показаны как нулевые.";
            if(teams.length()==0)return "Память пуста. Профили появятся после сохранения истории матчей.";
            out.append("Память команд · один источник, без независимого подтверждения");
            for(int k=0;k<teams.length();k++){
                JSONObject t=teams.optJSONObject(k);if(t==null)continue;
                out.append("\n\n").append(t.optString("name")).append("\n").append(table(t.optJSONObject("overall")))
                    .append("\nПоследние пять: ").append(table(t.optJSONObject("last_five")))
                    .append("\nДома: ").append(table(t.optJSONObject("home")))
                    .append("\nВ гостях: ").append(table(t.optJSONObject("away")));
                JSONObject form=t.optJSONObject("contextual_form");
                if(form!=null&&!form.isNull("opponent_adjusted_ppg")){
                    out.append(String.format(RU,
                        "\nФорма с поправкой на соперников: %.2f против %.2f без поправки · %d матчей",
                        form.optDouble("opponent_adjusted_ppg"),form.optDouble("unadjusted_ppg_same_subset"),
                        form.optInt("eligible_matches")));
                }else out.append("\nДля поправки на силу соперников не хватает истории.");
            }
            return out.toString();
        }
        if("insights".equals(section)){
            JSONArray recent=research==null?null:research.optJSONArray("recent");
            if(recent==null||recent.length()==0)return research!=null&&"RESEARCH_UNAVAILABLE".equals(research.optString("status"))?
                "Исследовательский журнал недоступен.":
                "Сохранённых предматчевых записей RESEARCH пока нет. Тактика, симуляция и выводы не подставляются.";
            out.append("Аналитика сохранённых прогнозов · один источник").append("\nПоказаны последние записи, не VERIFIED.");
            for(int k=0;k<recent.length();k++)analysisCard(out,recent.optJSONObject(k),true);
            return out.toString();
        }
        return "Данные раздела недоступны";
    }
}
