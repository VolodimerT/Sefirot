package org.sefirot.genesis;
import android.Manifest;
import android.app.*;
import android.content.*;
import android.content.pm.PackageManager;
import android.os.Build;
import org.json.JSONObject;

final class CompletionNotifier {
    private static final String CHANNEL="genesis_research";
    private CompletionNotifier(){}
    static void request(Activity owner) {
        if (Build.VERSION.SDK_INT<33 ||
            owner.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)==PackageManager.PERMISSION_GRANTED) return;
        android.content.SharedPreferences settings=owner.getSharedPreferences("genesis-notices", Context.MODE_PRIVATE);
        if (settings.getBoolean("asked",false)) return;
        settings.edit().putBoolean("asked",true).apply();
        owner.requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS},2012);
    }
    static void completed(Context ctx, JSONObject receipt) {
        JSONObject outcomes=receipt.optJSONObject("outcomes");
        int n=outcomes==null ? 0 : outcomes.optInt("SCORED");
        if (n<=0 || (Build.VERSION.SDK_INT>=33 &&
            ctx.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)!=PackageManager.PERMISSION_GRANTED)) return;
        NotificationManager nm=ctx.getSystemService(NotificationManager.class);
        if(nm==null || !nm.areNotificationsEnabled())return;
        Notification.Builder out;
        if(Build.VERSION.SDK_INT>=26){
            nm.createNotificationChannel(new NotificationChannel(CHANNEL,"Исследования GENESIS",NotificationManager.IMPORTANCE_DEFAULT));
            out=new Notification.Builder(ctx,CHANNEL);
        }else out=new Notification.Builder(ctx);
        Intent launch=new Intent(ctx,MainActivity.class);
        launch.setFlags(Intent.FLAG_ACTIVITY_NEW_TASK|Intent.FLAG_ACTIVITY_CLEAR_TOP);
        PendingIntent open=PendingIntent.getActivity(ctx,13,launch,
            PendingIntent.FLAG_UPDATE_CURRENT|PendingIntent.FLAG_IMMUTABLE);
        out.setContentTitle("GENESIS: есть новая оценка")
            .setContentText("Проверено матчей: "+n+". Открой журнал.")
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setVisibility(Notification.VISIBILITY_PRIVATE).setAutoCancel(true).setContentIntent(open);
        nm.notify(719,out.build());
    }
}
