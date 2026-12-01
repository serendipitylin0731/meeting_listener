package cn.serendipitylin.meeting;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.res.Configuration;
import android.graphics.Insets;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.view.WindowInsets;
import android.webkit.CookieManager;
import android.webkit.PermissionRequest;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.view.View;
import android.widget.FrameLayout;
import android.widget.Toast;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.ArrayList;
import java.util.Arrays;

public final class MeetingActivity extends Activity {
    private static final String HOST = "www.serendipity-lin.cn";
    private static final String ENTRY = "https://" + HOST + "/static/android/mobile/index.html";
    private static final int MIC = 1, PICK = 2, SAVE = 3;
    private WebView web;
    private FrameLayout frame;
    private PermissionRequest microphone;
    private ValueCallback<Uri[]> fileCallback;
    private Uri exportUri;

    private static boolean merchant(Uri uri) {
        return uri != null && "https".equals(uri.getScheme()) && HOST.equals(uri.getHost())
                && (uri.getPort() == -1 || uri.getPort() == 443) && uri.getUserInfo() == null;
    }

    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        web = new WebView(this);
        frame = new FrameLayout(this);
        frame.addView(web);
        setContentView(frame);
        applySystemAppearance();
        if (Build.VERSION.SDK_INT >= 30) {
            frame.setOnApplyWindowInsetsListener((v, insets) -> {
                Insets bars = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
                v.setPadding(bars.left, bars.top, bars.right, bars.bottom);
                return WindowInsets.CONSUMED;
            });
            getWindow().setDecorFitsSystemWindows(false);
            frame.requestApplyInsets();
        }
        WebSettings settings = web.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setUserAgentString(settings.getUserAgentString() + " EvidenceFlowAndroid/1");
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        CookieManager.getInstance().setAcceptThirdPartyCookies(web, false);
        web.setWebViewClient(new WebViewClient() {
            @Override public void onPageFinished(WebView view, String url) {
                if (merchant(Uri.parse(url))) applySystemAppearance();
            }
            @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri uri = request.getUrl();
                if (merchant(uri)) return false;
                if (!request.isForMainFrame()) return true;
                String host = uri.getHost();
                if ("https".equals(uri.getScheme()) && host != null &&
                        (host.endsWith(".alipay.com") || host.endsWith(".alipaydev.com"))) {
                    try { startActivity(new Intent(Intent.ACTION_VIEW, uri)); }
                    catch (ActivityNotFoundException e) { note("请安装可打开支付宝收银台的浏览器"); }
                }
                return true;
            }
            @Override public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request.isForMainFrame() && !isFinishing())
                    new AlertDialog.Builder(MeetingActivity.this).setMessage("连接失败，请检查网络后重试。")
                            .setPositiveButton("重试",(dialog,which)->web.reload())
                            .setNegativeButton("关闭",(dialog,which)->finish()).show();
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override public void onPermissionRequest(PermissionRequest request) {
                if (!merchant(request.getOrigin()) || !Arrays.asList(request.getResources()).contains(PermissionRequest.RESOURCE_AUDIO_CAPTURE)) {
                    request.deny(); return;
                }
                if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
                    request.grant(new String[]{PermissionRequest.RESOURCE_AUDIO_CAPTURE}); return;
                }
                if (microphone != null) { request.deny(); return; }
                microphone = request;
                requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, MIC);
            }
            @Override public void onPermissionRequestCanceled(PermissionRequest request) {
                if (microphone == request) microphone = null;
            }
            @Override public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback, FileChooserParams params) {
                if (fileCallback != null) fileCallback.onReceiveValue(null);
                fileCallback = callback;
                Intent picker = new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE);
                ArrayList<String> types = new ArrayList<>();
                for (String group : params.getAcceptTypes())
                    for (String item : group.split(",")) if (item.contains("/")) types.add(item.trim());
                picker.setType(types.size()==1 ? types.get(0) : "*/*");
                if (types.size()>1) picker.putExtra(Intent.EXTRA_MIME_TYPES, types.toArray(new String[0]));
                picker.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, params.getMode()==FileChooserParams.MODE_OPEN_MULTIPLE);
                try { startActivityForResult(picker, PICK); }
                catch (ActivityNotFoundException e) { callback.onReceiveValue(null); fileCallback=null; note("无法打开文件选择器"); }
                return true;
            }
        });
        web.setDownloadListener((url,agent,disposition,mime,size)->chooseExport(Uri.parse(url)));
        if (saved != null && saved.containsKey("export")) exportUri=Uri.parse(saved.getString("export"));
        if (saved == null || web.restoreState(saved) == null) web.loadUrl(ENTRY);
    }

    @Override public void onConfigurationChanged(Configuration config) {
        super.onConfigurationChanged(config);
        applySystemAppearance();
    }

    private void applySystemAppearance() {
        boolean dark = (getResources().getConfiguration().uiMode & Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES;
        int color = dark ? 0xff101621 : 0xfff4f6fb;
        frame.setBackgroundColor(color);
        getWindow().setStatusBarColor(color);
        getWindow().setNavigationBarColor(color);
        int icons = View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
        View decor = getWindow().getDecorView();
        int flags = decor.getSystemUiVisibility();
        decor.setSystemUiVisibility(dark ? flags & ~icons : flags | icons);
        web.evaluateJavascript("window.androidSystemDark=" + dark + ";if(typeof applyTheme==='function')applyTheme()", null);
    }

    @Override public void onRequestPermissionsResult(int code,String[] permissions,int[] result) {
        super.onRequestPermissionsResult(code,permissions,result);
        if (code == MIC && microphone != null) {
            if (result.length>0 && result[0]==PackageManager.PERMISSION_GRANTED) microphone.grant(new String[]{PermissionRequest.RESOURCE_AUDIO_CAPTURE});
            else microphone.deny();
            microphone=null;
        }
    }

    private void chooseExport(Uri uri) {
        String path = uri.getPath();
        if (!merchant(uri) || path==null || !path.startsWith("/api/") || !path.matches(".*/summary/export/(md|docx)")) return;
        boolean word = path.endsWith("/docx");
        Intent save = new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                .setType(word ? "application/vnd.openxmlformats-officedocument.wordprocessingml.document" : "text/markdown")
                .putExtra(Intent.EXTRA_TITLE, word ? "会议纪要.docx" : "会议纪要.md");
        exportUri = uri;
        try { startActivityForResult(save,SAVE); }
        catch (ActivityNotFoundException e) { exportUri=null; note("无法打开保存位置"); }
    }

    private void saveExport(Uri source, Uri target) {
        String cookie = CookieManager.getInstance().getCookie(source.toString());
        new Thread(() -> {
            HttpURLConnection conn=null;
            try {
                conn=(HttpURLConnection)new URL(source.toString()).openConnection();
                conn.setInstanceFollowRedirects(false);
                conn.setConnectTimeout(15000); conn.setReadTimeout(30000);
                if (cookie!=null) conn.setRequestProperty("Cookie",cookie);
                if (conn.getResponseCode()!=200) throw new java.io.IOException();
                try (InputStream in=conn.getInputStream(); OutputStream out=getContentResolver().openOutputStream(target,"wt")) {
                    if (out==null) throw new java.io.IOException();
                    byte[] buf=new byte[16384]; int n;
                    while ((n=in.read(buf))!=-1) out.write(buf,0,n);
                }
                runOnUiThread(()->note("纪要已保存"));
            } catch (Exception error) { runOnUiThread(()->note("导出失败，请重试")); }
            finally { if (conn!=null) conn.disconnect(); }
        }).start();
    }

    @Override public void onActivityResult(int code,int status,Intent result) {
        super.onActivityResult(code,status,result);
        if (code==PICK && fileCallback!=null) {
            ArrayList<Uri> files=new ArrayList<>();
            if (status==RESULT_OK && result!=null) {
                if (result.getClipData()!=null) {
                    for (int i=0;i<result.getClipData().getItemCount();i++)
                        addDocument(files,result.getClipData().getItemAt(i).getUri());
                } else addDocument(files,result.getData());
            }
            fileCallback.onReceiveValue(files.isEmpty() ? null : files.toArray(new Uri[0])); fileCallback=null;
        } else if (code==SAVE) {
            Uri target=(result==null ? null : result.getData());
            if (status==RESULT_OK && exportUri!=null && target!=null && "content".equals(target.getScheme())) saveExport(exportUri,target);
            exportUri=null;
        }
    }
    private void addDocument(ArrayList<Uri> files,Uri uri) {
        if (uri!=null && "content".equals(uri.getScheme())) files.add(uri);
    }
    private void note(String msg) { Toast.makeText(this,msg,Toast.LENGTH_SHORT).show(); }
    @Override public void onBackPressed() {
        web.evaluateJavascript("typeof mobileBack === 'function' && mobileBack()",result->{
            if (!"true".equals(result)) finish();
        });
    }
    @Override public void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        web.saveState(out);
        if (exportUri!=null) out.putString("export",exportUri.toString());
    }
    @Override protected void onResume() {
        super.onResume(); web.onResume();
        web.evaluateJavascript("if(typeof mobileRestoreOrder==='function')mobileRestoreOrder()",null);
    }
    @Override protected void onPause() { CookieManager.getInstance().flush(); web.onPause(); super.onPause(); }
    @Override protected void onDestroy() {
        if (fileCallback!=null) fileCallback.onReceiveValue(null);
        if (microphone!=null) microphone.deny();
        web.destroy(); super.onDestroy();
    }
}
