package org.sefirot.genesis;
import java.io.IOException;
import java.net.*;
import java.security.cert.CertificateException;
import javax.net.ssl.SSLHandshakeException;
public final class TransportTypes {
 static void check(Throwable e,String stage,String want){
  String actual=OpenLigaTransport.failure(e,stage);
  if(!want.equals(actual))throw new AssertionError(actual+" != "+want);
 }
 public static void main(String[] args)throws Exception{
  check(new UnknownHostException("not logged"),"CONNECT","DNS");
  check(new NoRouteToHostException(),"CONNECT","NO_ROUTE");
  check(new ConnectException(),"CONNECT","CONNECT_FAILED");
  check(new SocketTimeoutException(),"CONNECT","CONNECT_TIMEOUT");
  check(new SocketTimeoutException(),"HEADERS","HEADERS_TIMEOUT");
  check(new SocketTimeoutException(),"BODY","READ_TIMEOUT");
  check(new SSLHandshakeException("private"),"CONNECT","TLS_HANDSHAKE");
  SSLHandshakeException wrapped=new SSLHandshakeException("private");
  wrapped.initCause(new CertificateException("private"));check(wrapped,"CONNECT","TLS_CERTIFICATE");
  check(new SecurityException("private"),"CONNECT","ANDROID_PERMISSION");
  check(new IOException("private"),"HEADERS","NETWORK_IO");
  SSLHandshakeException nestedDns=new SSLHandshakeException("private");
  nestedDns.initCause(new UnknownHostException("private"));
  for(String stage:new String[]{"CONNECT","HEADERS","BODY"}){
   OpenLigaTransport.Response tls=OpenLigaTransport.failed(nestedDns,stage,!stage.equals("CONNECT"));
   if(!tls.diagnostic().equals("TLS_HANDSHAKE")||tls.preconnect())throw new AssertionError("nested DNS must remain TLS");
  }
  for(Throwable e:new Throwable[]{new UnknownHostException(),new NoRouteToHostException()}){
   if(!OpenLigaTransport.failed(e,"CONNECT",false).preconnect())throw new AssertionError("no proof for raw preconnect");
   if(OpenLigaTransport.failed(e,"BODY",true).preconnect())throw new AssertionError("unsafe shortcut after response");
   if(OpenLigaTransport.failed(e,"HEADERS",true).preconnect())throw new AssertionError("unsafe shortcut after connect");
  }
  System.out.println("PASS 10 transport categories and 9 preconnect boundary assertions (no network)");
 }
}
