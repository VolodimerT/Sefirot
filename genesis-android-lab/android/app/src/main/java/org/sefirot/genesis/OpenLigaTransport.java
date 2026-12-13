package org.sefirot.genesis;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.URL;
import java.net.SocketTimeoutException;
import java.net.UnknownHostException;
import java.net.NoRouteToHostException;
import java.net.ConnectException;
import java.net.ProtocolException;
import java.security.cert.CertPathValidatorException;
import java.security.cert.CertificateException;
import javax.net.ssl.SSLException;
import javax.net.ssl.HttpsURLConnection;

/** Only the bounded, public OpenLigaDB Bundesliga matchday endpoint. */
public final class OpenLigaTransport {
    private static final int MAX = 2 * 1024 * 1024;
    private static final String HOST = "https://api.openligadb.de/";
    private OpenLigaTransport() {}

    public static final class Response {
        private final int status;
        private final String etag, retryAfter;
        private final byte[] body;
        private final String diagnostic;
        private final boolean preconnect;
        Response(int status, String etag, String retryAfter, byte[] body) {
            this(status, etag, retryAfter, body, null);
        }
        Response(int status, String etag, String retryAfter, byte[] body, String diagnostic) {
            this(status,etag,retryAfter,body,diagnostic,false);
        }
        Response(int status, String etag, String retryAfter, byte[] body, String diagnostic, boolean preconnect) {
            this.status=status; this.etag=etag; this.retryAfter=retryAfter; this.body=body;
            this.diagnostic=diagnostic; this.preconnect=preconnect;
        }
        public boolean preconnect() { return preconnect; }
        public String diagnostic() { return diagnostic; }
        public int status() { return status; }
        public String etag() { return etag; }
        public String retryAfter() { return retryAfter; }
        public byte[] body() { return body; }
    }

    public static Response get(boolean marker, int season, int day, String etag) throws IOException {
        if (season < 1990 || season > 9998 || day < 1 || day > 34) {
            throw new IOException("Invalid Bundesliga matchday");
        }
        String path = (marker ? "getlastchangedate" : "getmatchdata") + "/bl1/" + season + "/" + day;
        return read(path, etag, marker ? 256 : MAX);
    }

    public static Response currentGroup() throws IOException {
        return read("getcurrentgroup/bl1", null, 2048);
    }

    static String failure(Throwable problem, String stage) {
        // Type-only classification. Messages may contain device or proxy details.
        boolean ssl=false, dns=false, noRoute=false, timeout=false, refused=false, protocol=false;
        for(Throwable e=problem, next;e!=null; e=next) {
            if(e instanceof SecurityException)return "ANDROID_PERMISSION";
            if(e instanceof CertificateException||e instanceof CertPathValidatorException)return "TLS_CERTIFICATE";
            ssl|=e instanceof SSLException; dns|=e instanceof UnknownHostException;
            noRoute|=e instanceof NoRouteToHostException; timeout|=e instanceof SocketTimeoutException;
            refused|=e instanceof ConnectException; protocol|=e instanceof ProtocolException;
            next=e.getCause();
            if(next==e)break;
        }
        if(ssl)return "TLS_HANDSHAKE";
        if(dns)return "DNS";
        if(noRoute)return "NO_ROUTE";
        if(timeout)return stage.equals("CONNECT")?"CONNECT_TIMEOUT":stage.equals("BODY")?"READ_TIMEOUT":"HEADERS_TIMEOUT";
        if(refused)return "CONNECT_FAILED";
        if(protocol)return "HTTPS_PROTOCOL";
        return problem instanceof IOException?"NETWORK_IO":"ANDROID_TRANSPORT";
    }

    static Response failed(Throwable problem,String stage,boolean connectReturned) {
        String label=failure(problem,stage);
        // A concrete top-level resolver/route error on the first connect call
        // is the only shortcut; after connect returns, fail closed even if
        // resolving a nested address fails during headers or body processing.
        boolean early=!connectReturned&&stage.equals("CONNECT")&&
                (("DNS".equals(label)&&problem instanceof UnknownHostException)||
                 ("NO_ROUTE".equals(label)&&problem instanceof NoRouteToHostException));
        return new Response(0,null,null,null,label,early);
    }

    private static Response read(String path, String etag, int cap) {
        long deadline = System.nanoTime() + 16_000_000_000L;
        HttpsURLConnection conn = null;
        String stage = "CONNECT";
        boolean connectReturned=false;
        try {
            conn = (HttpsURLConnection) new URL(HOST + path).openConnection();
            conn.setInstanceFollowRedirects(false);
            conn.setUseCaches(false);
            conn.setConnectTimeout(6_000);
            conn.setReadTimeout(6_000);
            conn.setRequestProperty("User-Agent","SEFIROT-GENESIS-LAB/0.3 (+https://github.com/VolodimerT/Sefirot)");
            conn.setRequestProperty("Accept","application/json");
            conn.setRequestProperty("Accept-Encoding","identity");
            if (etag != null && etag.matches("[\\x21-\\x7e]{1,255}")) conn.setRequestProperty("If-None-Match",etag);
            conn.connect();
            connectReturned=true;
            stage = "HEADERS";
            int status=conn.getResponseCode();
            String newEtag=conn.getHeaderField("ETag"), retry=conn.getHeaderField("Retry-After");
            if(status!=200) return new Response(status,newEtag,retry,null);
            String enc=conn.getContentEncoding();
            if(enc!=null && !"identity".equalsIgnoreCase(enc)) return new Response(0,null,null,null,"ENCODING");
            int size=conn.getContentLength();
            if(size>cap) return new Response(0,null,null,null,"BODY_LIMIT");
            stage = "BODY";
            try (InputStream input=conn.getInputStream(); ByteArrayOutputStream out=new ByteArrayOutputStream()) {
                byte[] chunk=new byte[8192];
                while(true) {
                    if(System.nanoTime()>=deadline) return new Response(0,null,null,null,"BODY_DEADLINE");
                    int n=input.read(chunk);
                    if(n<0) break;
                    if(out.size()+n>cap) return new Response(0,null,null,null,"BODY_LIMIT");
                    out.write(chunk,0,n);
                }
                if(System.nanoTime()>deadline)return new Response(0,null,null,null,"BODY_DEADLINE");
                if(out.size()==0)return new Response(0,null,null,null,"EMPTY_BODY");
                return new Response(status,newEtag,retry,out.toByteArray());
            }
        } catch (IOException | RuntimeException e) {
            return failed(e,stage,connectReturned);
        } finally {
            if(conn!=null)conn.disconnect();
        }
    }
}
