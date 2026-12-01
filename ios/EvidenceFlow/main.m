#import <UIKit/UIKit.h>
#import <WebKit/WebKit.h>

static NSString *const EFHost = @"www.serendipity-lin.cn";
static NSString *const EFEntry = @"https://www.serendipity-lin.cn/static/mobile/index.html";

static BOOL EFMerchant(NSURL *url) {
    return [url.scheme.lowercaseString isEqualToString:@"https"] &&
           [url.host.lowercaseString isEqualToString:EFHost] && (!url.port || url.port.integerValue == 443) &&
           !url.user && !url.password;
}

@interface EFMeetingView : UIViewController <WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate>
@property(nonatomic, strong) WKWebView *web;
@property(nonatomic, strong) NSMapTable<WKDownload *, NSURL *> *files;
@end

@implementation EFMeetingView
- (void)viewDidLoad {
    [super viewDidLoad];
    self.view.backgroundColor = UIColor.systemBackgroundColor;
    WKWebViewConfiguration *configuration = [WKWebViewConfiguration new];
    configuration.applicationNameForUserAgent = @"EvidenceFlowIOS/1";
    configuration.allowsInlineMediaPlayback = YES;
    self.web = [[WKWebView alloc] initWithFrame:CGRectZero configuration:configuration];
    self.web.navigationDelegate = self;
    self.web.UIDelegate = self;
    self.web.allowsBackForwardNavigationGestures = YES;
    self.web.translatesAutoresizingMaskIntoConstraints = NO;
    [self.view addSubview:self.web];
    UILayoutGuide *guide = self.view.safeAreaLayoutGuide;
    [NSLayoutConstraint activateConstraints:@[
        [self.web.topAnchor constraintEqualToAnchor:guide.topAnchor],
        [self.web.bottomAnchor constraintEqualToAnchor:guide.bottomAnchor],
        [self.web.leadingAnchor constraintEqualToAnchor:guide.leadingAnchor],
        [self.web.trailingAnchor constraintEqualToAnchor:guide.trailingAnchor]
    ]];
    self.files = [NSMapTable strongToStrongObjectsMapTable];
    [self.web loadRequest:[NSURLRequest requestWithURL:[NSURL URLWithString:EFEntry]]];
}

- (void)message:(NSString *)message retry:(BOOL)retry {
    if (self.presentedViewController) return;
    UIAlertController *alert = [UIAlertController alertControllerWithTitle:nil message:message preferredStyle:UIAlertControllerStyleAlert];
    if (retry) {
        [alert addAction:[UIAlertAction actionWithTitle:@"重试" style:UIAlertActionStyleDefault handler:^(UIAlertAction *action) {
            [self.web loadRequest:[NSURLRequest requestWithURL:[NSURL URLWithString:EFEntry]]];
        }]];
    }
    [alert addAction:[UIAlertAction actionWithTitle:@"关闭" style:UIAlertActionStyleCancel handler:nil]];
    [self presentViewController:alert animated:YES completion:nil];
}

- (void)webView:(WKWebView *)web decidePolicyForNavigationAction:(WKNavigationAction *)action
    decisionHandler:(void (^)(WKNavigationActionPolicy))decide {
    NSURL *url = action.request.URL;
    if (EFMerchant(url)) {
        decide(action.shouldPerformDownload ? WKNavigationActionPolicyDownload : WKNavigationActionPolicyAllow);
        return;
    }
    decide(WKNavigationActionPolicyCancel);
    if ([url.host.lowercaseString hasSuffix:@".alipay.com"] || [url.host.lowercaseString hasSuffix:@".alipaydev.com"])
        [self message:@"请前往网页端进行订阅购买" retry:NO];
}

- (void)webView:(WKWebView *)web decidePolicyForNavigationResponse:(WKNavigationResponse *)response
    decisionHandler:(void (^)(WKNavigationResponsePolicy))decide {
    if (!EFMerchant(response.response.URL)) { decide(WKNavigationResponsePolicyCancel); return; }
    NSHTTPURLResponse *http = (NSHTTPURLResponse *)response.response;
    NSString *disposition = [http valueForHTTPHeaderField:@"Content-Disposition"];
    decide([disposition.lowercaseString hasPrefix:@"attachment"] ? WKNavigationResponsePolicyDownload : WKNavigationResponsePolicyAllow);
}

- (void)webView:(WKWebView *)web didFailProvisionalNavigation:(WKNavigation *)navigation withError:(NSError *)error {
    if ([error.domain isEqualToString:NSURLErrorDomain] && error.code != NSURLErrorCancelled)
        [self message:@"无法连接服务器，请检查网络。" retry:YES];
}
- (void)webViewWebContentProcessDidTerminate:(WKWebView *)web { [web reload]; }

- (void)webView:(WKWebView *)web requestMediaCapturePermissionForOrigin:(WKSecurityOrigin *)origin
    initiatedByFrame:(WKFrameInfo *)frame type:(WKMediaCaptureType)type decisionHandler:(void (^)(WKPermissionDecision))decide {
    BOOL trusted = frame.mainFrame && [origin.protocol isEqualToString:@"https"] && [origin.host isEqualToString:EFHost] &&
                   (origin.port == 0 || origin.port == 443);
    decide(trusted && type == WKMediaCaptureTypeMicrophone ? WKPermissionDecisionPrompt : WKPermissionDecisionDeny);
}

- (void)webView:(WKWebView *)web runJavaScriptAlertPanelWithMessage:(NSString *)message initiatedByFrame:(WKFrameInfo *)frame
    completionHandler:(void (^)(void))finish {
    if (!frame.mainFrame || self.presentedViewController) { finish(); return; }
    UIAlertController *alert = [UIAlertController alertControllerWithTitle:nil message:message preferredStyle:UIAlertControllerStyleAlert];
    [alert addAction:[UIAlertAction actionWithTitle:@"确定" style:UIAlertActionStyleDefault handler:^(UIAlertAction *action) { finish(); }]];
    [self presentViewController:alert animated:YES completion:nil];
}
- (void)webView:(WKWebView *)web runJavaScriptConfirmPanelWithMessage:(NSString *)message initiatedByFrame:(WKFrameInfo *)frame
    completionHandler:(void (^)(BOOL))finish {
    if (!frame.mainFrame || self.presentedViewController) { finish(NO); return; }
    UIAlertController *alert = [UIAlertController alertControllerWithTitle:nil message:message preferredStyle:UIAlertControllerStyleAlert];
    [alert addAction:[UIAlertAction actionWithTitle:@"取消" style:UIAlertActionStyleCancel handler:^(UIAlertAction *action) { finish(NO); }]];
    [alert addAction:[UIAlertAction actionWithTitle:@"确定" style:UIAlertActionStyleDefault handler:^(UIAlertAction *action) { finish(YES); }]];
    [self presentViewController:alert animated:YES completion:nil];
}

- (void)webView:(WKWebView *)web navigationAction:(WKNavigationAction *)action didBecomeDownload:(WKDownload *)download { download.delegate = self; }
- (void)webView:(WKWebView *)web navigationResponse:(WKNavigationResponse *)response didBecomeDownload:(WKDownload *)download { download.delegate = self; }
- (void)download:(WKDownload *)download willPerformHTTPRedirection:(NSHTTPURLResponse *)response newRequest:(NSURLRequest *)request
    decisionHandler:(void (^)(WKDownloadRedirectPolicy))decide {
    decide(EFMerchant(request.URL) ? WKDownloadRedirectPolicyAllow : WKDownloadRedirectPolicyCancel);
}
- (void)download:(WKDownload *)download decideDestinationUsingResponse:(NSURLResponse *)response suggestedFilename:(NSString *)name
    completionHandler:(void (^)(NSURL *))finish {
    NSURL *url = response.URL;
    if (!EFMerchant(url) || ![url.path hasPrefix:@"/api/"] || ![url.path containsString:@"/summary/export/"] ||
        ![@[@"md", @"docx"] containsObject:url.lastPathComponent]) { finish(nil); return; }
    NSURL *folder = [[NSURL fileURLWithPath:NSTemporaryDirectory() isDirectory:YES] URLByAppendingPathComponent:NSUUID.UUID.UUIDString isDirectory:YES];
    if (![NSFileManager.defaultManager createDirectoryAtURL:folder withIntermediateDirectories:YES attributes:nil error:nil]) { finish(nil); return; }
    NSString *filename = name.lastPathComponent;
    if (![filename.pathExtension.lowercaseString isEqualToString:url.lastPathComponent]) filename = [@"会议纪要" stringByAppendingPathExtension:url.lastPathComponent];
    NSURL *file = [folder URLByAppendingPathComponent:filename];
    [self.files setObject:file forKey:download]; finish(file);
}
- (void)download:(WKDownload *)download didFailWithError:(NSError *)error resumeData:(NSData *)data {
    NSURL *file = [self.files objectForKey:download];
    if (file) [NSFileManager.defaultManager removeItemAtURL:file.URLByDeletingLastPathComponent error:nil];
    [self.files removeObjectForKey:download];
    if (error.code != NSURLErrorCancelled) [self message:@"导出失败，请重试。" retry:NO];
}
- (void)downloadDidFinish:(WKDownload *)download {
    NSURL *file = [self.files objectForKey:download]; [self.files removeObjectForKey:download];
    if (!file) return;
    UIActivityViewController *share = [[UIActivityViewController alloc] initWithActivityItems:@[file] applicationActivities:nil];
    share.popoverPresentationController.sourceView = self.view;
    share.popoverPresentationController.sourceRect = CGRectMake(CGRectGetMidX(self.view.bounds), CGRectGetMidY(self.view.bounds), 1, 1);
    share.completionWithItemsHandler = ^(UIActivityType type, BOOL completed, NSArray *items, NSError *error) {
        [NSFileManager.defaultManager removeItemAtURL:file.URLByDeletingLastPathComponent error:nil];
    };
    [self presentViewController:share animated:YES completion:nil];
}
@end

@interface EFScene : UIResponder <UIWindowSceneDelegate>
@property(nonatomic, strong) UIWindow *window;
@end
@implementation EFScene
- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session options:(UISceneConnectionOptions *)options {
    if (![scene isKindOfClass:UIWindowScene.class]) return;
    self.window = [[UIWindow alloc] initWithWindowScene:(UIWindowScene *)scene];
    self.window.rootViewController = [EFMeetingView new];
    [self.window makeKeyAndVisible];
}
@end

@interface EFApp : UIResponder <UIApplicationDelegate>
@end
@implementation EFApp
@end

int main(int argc, char *argv[]) {
    @autoreleasepool { return UIApplicationMain(argc, argv, nil, NSStringFromClass(EFApp.class)); }
}
