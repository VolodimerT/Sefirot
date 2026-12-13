package org.sefirot.genesis;

import java.util.Iterator;
import org.json.JSONArray;
import org.json.JSONObject;

final class FootballArchiveCards {
    private static String club(JSONObject clubs,String id){
        return clubs==null?"Wyscout "+id:clubs.optString(id,"Wyscout "+id);
    }
    private static void events(StringBuilder out,JSONObject sample){
        if(sample==null||"NO_SAMPLE".equals(sample.optString("sample_scope"))) {
            out.append("\nИгровые события для этой карточки не покрыты.");return;
        }
        JSONObject e=sample.optJSONObject("events");
        JSONArray fixtures=sample.optJSONArray("fixture_groups");
        if(e==null||fixtures==null)return;
        out.append("\nТолько выборка: ").append(fixtures.length()).append(" групп событий. Это не статистика за сезон.");
        eventCounts(out,e);
    }
    private static void eventCounts(StringBuilder out,JSONObject e){
        if(e==null)return;
        String[] keys={"Shot","Corner","Foul","Cross","Ground attacking duel","Ground defending duel","Clearance"};
        String[] names={"удары","угловые","фолы","навесы","единоборства в атаке","единоборства в защите","выносы"};
        for(int i=0;i<keys.length;i++)if(e.has(keys[i]))
            out.append("\n").append(names[i]).append(": ").append(e.optInt(keys[i]));
    }

    static String render(JSONObject result){
        String kind=result.optString("category");
        JSONObject row=result.optJSONObject("item");
        JSONObject clubs=result.optJSONObject("club_names");
        StringBuilder out=new StringBuilder("Wyscout · Бундеслига 2017/18\nТолько исторический архив. Не источник текущих составов и прогнозов.");
        if(row==null){
            JSONArray choices=result.optJSONArray("choices");
            if(choices==null||choices.length()==0)return out.append("\n\nНичего не найдено. Введи имя игрока, клуб или ID из архива.").toString();
            out.append("\n\nУточни поиск по ID:");
            for(int i=0;i<choices.length();i++){
                JSONObject a=choices.optJSONObject(i); if(a!=null)out.append("\n").append(a.optString("name")).append(" · ").append(a.optString("id"));
            }
            return out.toString();
        }
        if(!"HISTORICAL_AVAILABLE".equals(row.optString("status")))
            return out.append("\n\nЭтот ID отсутствует в архиве.").toString();
        out.append("\n");
        switch(kind){
          case "overview":{
            out.append("\nМатчей: ").append(row.optInt("matches")).append(" · клубов: ").append(row.optInt("team_count"))
               .append("\nИгроков с карточкой: ").append(row.optInt("players_with_catalog"))
               .append("\nТренер известен в ").append(row.optInt("coach_known_slots")).append(" из ").append(row.optInt("team_slots")).append(" записей команд.")
               .append("\nСобытия: ").append(row.optInt("event_records")).append(" записей в ").append(row.optInt("event_fixture_groups"))
               .append(" группах, последняя обрывается.\n");
            JSONArray choices=result.optJSONArray("choices");
            if(choices!=null)for(int i=0;i<choices.length();i++){
                JSONObject a=choices.optJSONObject(i);if(a!=null)out.append("\n").append(a.optString("name")).append(" · ").append(a.optString("id"));
            }
            break;
          }
          case "team":{
            out.append("\n").append(club(clubs,row.optString("team"))).append(" · матчей: ").append(row.optInt("matches"));
            JSONObject depth=row.optJSONObject("squad_depth");
            if(depth!=null){
                out.append("\nВыходили в старте: ").append(depth.optInt("distinct_starters")).append(" игроков")
                   .append("\nБыли в запасе: ").append(depth.optInt("distinct_bench_ids"))
                   .append("\nЗафиксировано замен: ").append(depth.optInt("recorded_substitutions"));
                if(!depth.isNull("avg_starting_xi_overlap"))out.append("\nСовпадение стартового состава между соседними матчами: ")
                         .append(depth.optDouble("avg_starting_xi_overlap")).append(" из 11");
            }
            out.append("\nТренер известен для ").append(row.optInt("coach_known_matches")).append(" игр.");
            JSONArray changes=row.optJSONArray("changes");
            if(changes!=null)for(int i=0;i<changes.length();i++){
                JSONObject c=changes.optJSONObject(i);if(c!=null)out.append("\nСмена наблюдаемого ID: ")
                     .append(c.optInt("previous_coach")).append(" → ").append(c.optInt("next_coach"));
            }
            out.append("\nКачество замен и эффект смены тренера не оценены.");
            events(out,row.optJSONObject("events"));
            break;
          }
          case "player":{
            JSONObject info=row.optJSONObject("directory");
            out.append("\n").append(info==null?"Игрок Wyscout "+row.optString("player"):info.optString("name"))
               .append("\nВ старте: ").append(row.optInt("reported_starts")).append(" · в запасе: ").append(row.optInt("recorded_bench"))
               .append("\nВыходов на замену: ").append(row.optInt("subbed_in")).append(" · голы: ").append(row.optInt("recorded_player_goals"))
               .append("\nТравмы, дисквалификации, минуты и оценка вклада: неизвестны.");
            events(out,row.optJSONObject("events"));
            break;
          }
          case "coach":{
            out.append("\nАрхивный тренер Wyscout ").append(row.optString("coach"));
            JSONObject teams=row.optJSONObject("teams");
            if(teams!=null)for(Iterator<String> keys=teams.keys();keys.hasNext();){
                String id=keys.next();JSONObject t=teams.optJSONObject(id);
                if(t!=null)out.append("\n").append(club(clubs,id)).append(": ").append(t.optInt("n")).append(" игр · ")
                    .append(t.optDouble("points_per_match")).append(" очка за матч");
            }
            out.append("\nСхемы, адаптация к сопернику и причинный вклад не установлены.");
            break;
          }
          case "fixture":{
            JSONObject m=row.optJSONObject("match");
            JSONObject sides=m==null?null:m.optJSONObject("squads");
            JSONObject h=sides==null?null:sides.optJSONObject("home"),a=sides==null?null:sides.optJSONObject("away");
            if(h!=null&&a!=null){
                String hn=club(clubs,h.optString("team")),an=club(clubs,a.optString("team"));
                out.append("\n").append(hn).append(" ").append(h.optInt("score")).append(":").append(a.optInt("score")).append(" ").append(an);
                JSONObject sample=row.optJSONObject("event_summary");
                JSONObject es=sample==null?null:sample.optJSONObject("team_events");
                if(es!=null){
                    out.append("\nДоступна ограниченная выборка событий: ").append(sample.optInt("count"));
                    if("TRUNCATED_LAST_GROUP".equals(sample.optString("scope")))out.append(" · группа обрывается");
                    out.append("\n").append(hn);eventCounts(out,es.optJSONObject(h.optString("team")));
                    out.append("\n").append(an);eventCounts(out,es.optJSONObject(a.optString("team")));
                }else out.append("\nИгровых событий в проверенной выборке нет.");
            }
            out.append("\nСхема и доступность состава до матча не подтверждены.");
            break;
          }
          default:break;
        }
        return out.append("\n\nWyscout / Pappalardo и Massucco · CC BY 4.0\nhttps://doi.org/10.6084/m9.figshare.c.4415000.v2").toString();
    }
}
