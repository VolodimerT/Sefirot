package org.sefirot.genesis;

import android.app.job.*;
import android.content.*;
import android.os.*;
import java.util.concurrent.*;
import org.json.JSONObject;

public final class PollWorker extends JobService {
    private static final int JOB_ID = 719;
    private static final String PREFS = "autopilot-runtime";
    private static final ExecutorService IO = Executors.newSingleThreadExecutor();
    private Future<?> task;
    private int epoch;

    static synchronized boolean schedule(Context c) {
        try {
            JobScheduler s = c.getSystemService(JobScheduler.class);
            if (s.getPendingJob(JOB_ID) != null) return true;  // Do not reset its periodic window on launch.
            return s.schedule(new JobInfo.Builder(JOB_ID, new ComponentName(c, PollWorker.class))
                    .setPersisted(true).setPeriodic(15L * 60 * 1000).build()) == JobScheduler.RESULT_SUCCESS;
        } catch (RuntimeException e) {
            return false;
        }
    }

    static JSONObject status(Context c) {
        JSONObject result = new JSONObject();
        try {
            result.put("scheduled", c.getSystemService(JobScheduler.class).getPendingJob(JOB_ID) != null);
            SharedPreferences prefs = c.getSharedPreferences(PREFS, MODE_PRIVATE);
            for (String key : new String[]{"started_at_ms", "completed_at_ms", "stopped_at_ms"}) {
                if (prefs.contains(key)) result.put(key, prefs.getLong(key, 0));
            }
            for (String key : new String[]{"queue_status", "provider_status", "research_status",
                    "history_status", "next_attempt_utc", "cooldown_reason", "last_stage", "network_diagnostic",
                    "checkpoint_status"}) {
                if (prefs.contains(key)) result.put(key, prefs.getString(key, ""));
            }
            if (prefs.contains("http_status")) result.put("http_status", prefs.getInt("http_status", 0));
        } catch (Exception ignored) {}
        return result;
    }

    private JSONObject request(String action) throws Exception {
        String json = new JSONObject().put("action", action).toString();
        return new JSONObject(Engine.dispatch(getApplicationContext(), json));
    }

    @Override public boolean onStartJob(JobParameters p) {
        final int generation = ++epoch;
        final SharedPreferences prefs = getSharedPreferences(PREFS, MODE_PRIVATE);
        prefs.edit().putLong("started_at_ms", System.currentTimeMillis()).apply();
        task = IO.submit(() -> {
            JSONObject queue = new JSONObject(), provider = new JSONObject(), history = new JSONObject();
            try { history = request("research_seed"); } catch (Exception ignored) {}
            if (Thread.currentThread().isInterrupted()) return;
            try {
                queue = request("poll");
                try { CompletionNotifier.completed(getApplicationContext(), queue); } catch (RuntimeException ignored) {}
            } catch (Exception ignored) {}
            if (Thread.currentThread().isInterrupted()) return;
            try { provider = request("provider_sync"); } catch (Exception ignored) {}
            if (Thread.currentThread().isInterrupted()) return;
            String checkpoint = "CHECKPOINT_FAILED";
            try { checkpoint = request("checkpoint").optString("status", checkpoint); } catch (Exception ignored) {}
            if (Thread.currentThread().isInterrupted()) return;
            final String localBackup = checkpoint;
            final JSONObject q = queue, o = provider, h = history;
            new Handler(Looper.getMainLooper()).post(() -> {
                if (epoch != generation) return;
                JSONObject r = o.optJSONObject("research");
                SharedPreferences.Editor edit = prefs.edit().putLong("completed_at_ms", System.currentTimeMillis())
                        .putString("queue_status", q.optString("status", "POLL_UNAVAILABLE"))
                        .putString("provider_status", o.optString("status", "PROVIDER_EXECUTION_ERROR"))
                        .putString("history_status", h.optString("status", "HISTORY_UNAVAILABLE"))
                        .putString("checkpoint_status", localBackup)
                        .putString("research_status", r == null ? "RESEARCH_NOT_RUN" : r.optString("status", "RESEARCH_UNAVAILABLE"));
                for (String key : new String[]{"next_attempt_utc", "cooldown_reason", "last_stage", "network_diagnostic"}) {
                    if (o.has(key)) edit.putString(key, o.optString(key)); else edit.remove(key);
                }
                if (o.has("http_status")) edit.putInt("http_status", o.optInt("http_status")); else edit.remove("http_status");
                edit.apply();
                // Source retries are controlled exclusively by the existing persisted rate policy.
                jobFinished(p, "POLL_UNAVAILABLE".equals(q.optString("status", "POLL_UNAVAILABLE")));
            });
        });
        return true;
    }

    @Override public boolean onStopJob(JobParameters p) {
        epoch++;
        if (task != null) task.cancel(true);
        getSharedPreferences(PREFS, MODE_PRIVATE).edit().putLong("stopped_at_ms", System.currentTimeMillis()).apply();
        return true;
    }
}
