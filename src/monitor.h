#import "command.h"
#import <AppKit/AppKit.h>
#import <Foundation/Foundation.h>

@interface Monitor : NSObject <NSMenuDelegate>

@property(nonatomic) NSString *name;
@property(nonatomic) Command *command;
@property(nonatomic) int interval;
@property(nonatomic) BOOL pauseWhenOpen;
@property(nonatomic) BOOL verboseLogging;
@property(atomic) BOOL isActive;
@property(nonatomic, copy) void (^onStop)(Monitor *monitor);

- (id)initWithConfig:(NSDictionary *)config;

- (void)start;
- (void)refresh;
- (void)stop;

@end

/* vim: set ft=objc: */
