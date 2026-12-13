package org.sefirot.genesis;
import android.content.Context;
import java.io.FileInputStream;
import java.io.FileNotFoundException;
import com.chaquo.python.Python;
import com.chaquo.python.PyObject;
import com.chaquo.python.android.AndroidPlatform;
final class Engine {
    private static synchronized PyObject module(Context c) {
        if (!Python.isStarted()) Python.start(new AndroidPlatform(c.getApplicationContext()));
        return Python.getInstance().getModule("android_bridge");
    }
    static synchronized String dispatch(Context c,String json) {
        return module(c).callAttr("dispatch", c.getFilesDir().getAbsolutePath(),json).toString();
    }
    static synchronized String restore(Context c, String source) {
        return module(c).callAttr("restore",c.getFilesDir().getAbsolutePath(),source).toString();
    }
    static synchronized FileInputStream openCheckpoint(Context c) throws FileNotFoundException {
        String path=module(c).callAttr("checkpoint_path",c.getFilesDir().getAbsolutePath()).toString();
        if(path.isEmpty())throw new FileNotFoundException("Проверенной автокопии пока нет.");
        return new FileInputStream(path);
    }
    static synchronized String backup(Context c) {
        return module(c).callAttr("backup",c.getFilesDir().getAbsolutePath()).toString();
    }
}
