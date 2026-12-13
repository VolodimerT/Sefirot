package org.sefirot.genesis;
import android.content.Context;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;
import org.junit.Test;
import org.junit.runner.RunWith;
import static org.junit.Assert.*;
import org.json.JSONObject;
import java.io.*;
@RunWith(AndroidJUnit4.class)
public class EngineTest {
    @Test public void embeddedPythonAndSqlite() throws Exception {
        Context c=InstrumentationRegistry.getInstrumentation().getTargetContext();
        String sports;
        try(InputStream in=c.getAssets().open("demo.json")){sports=MainActivity.decode(in);}
        for(String mode:new String[]{"STANDARD","ADVANCED","EXPERT","GENESIS"}){
            JSONObject input=new JSONObject().put("action","run").put("mode",mode).put("sports",sports);
            JSONObject out=new JSONObject(Engine.dispatch(c,input.toString()));
            assertTrue(out.getBoolean("synthetic"));
            assertEquals("PROVISIONAL",out.getString("status"));
        }
        JSONObject journal=new JSONObject(Engine.dispatch(c,"{\"action\":\"journal\"}"));
        assertNotNull(journal.getJSONArray("local"));
        assertTrue(new File(Engine.backup(c)).isFile());
    }
}
