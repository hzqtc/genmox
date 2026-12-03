#import "AppDelegate.h"
#import "ConfigLoader.h"
#import "monitor.h"
#import <fcntl.h>
#import <unistd.h>

@implementation AppDelegate {
  NSString *configPath;
  NSMutableArray<Monitor *> *monitors;
  BOOL verboseLogging;
  dispatch_source_t configWatcher;
  dispatch_block_t pendingReload;
}

- (void)applicationDidFinishLaunching:(NSNotification *)notification {
  (void)notification;
  monitors = [[NSMutableArray alloc] init];

  NSArray *processArgs = [[NSProcessInfo processInfo] arguments];

  for (NSString *arg in processArgs) {
    if ([arg isEqualToString:@"--help"] || [arg isEqualToString:@"-h"]) {
      printf("Usage: %s [-f <config_file_path>] [-v|--verbose]\n",
             [[processArgs objectAtIndex:0] UTF8String]);
      printf("       %s [--help | -h]\n",
             [[processArgs objectAtIndex:0] UTF8String]);
      printf("\n");
      printf("Options:\n");
      printf(
          "  -f, --config-file <path>  Specify a JSON configuration file.\n");
      printf("  -v, --verbose             Log routine monitor executions.\n");
      printf(
          "  -h, --help                Display this help message and exit.\n");
      [NSApp terminate:nil];
      return;
    }
    if ([arg isEqualToString:@"--verbose"] || [arg isEqualToString:@"-v"]) {
      verboseLogging = YES;
    }
  }

  for (NSUInteger i = 0; i < [processArgs count]; i++) {
    NSString *arg = [processArgs objectAtIndex:i];
    if ([arg isEqualToString:@"--config-file"] || [arg isEqualToString:@"-f"]) {
      if (i + 1 < [processArgs count]) {
        configPath = [processArgs objectAtIndex:i + 1];
        NSLog(@"Using config file from command line: %@", configPath);
        break;
      }
    }
  }

  if (!configPath) {
    NSString *homeDir = NSHomeDirectory();
    NSString *userConfigPath =
        [homeDir stringByAppendingPathComponent:@".config/genmox.json"];
    if ([[NSFileManager defaultManager] fileExistsAtPath:userConfigPath]) {
      configPath = userConfigPath;
      NSLog(@"Using user config file: %@", configPath);
    }
  }

  if (!configPath) {
    NSLog(@"Error: No config file found.");
    [NSApp terminate:nil];
    return;
  }

  NSError *error = nil;
  NSArray *monitorConfigs = [ConfigLoader loadConfigFromFile:configPath
                                                       error:&error];
  if (!monitorConfigs) {
    NSLog(@"Error loading monitor configurations: %@", error);
    [NSApp terminate:nil];
    return;
  }

  [self startMonitors:monitorConfigs];
  [self watchConfigFile];
}

- (void)startMonitors:(NSArray *)monitorConfigs {
  __weak AppDelegate *weakSelf = self;
  for (NSDictionary *config in monitorConfigs) {
    Monitor *monitor = [[Monitor alloc] initWithConfig:config];
    if (monitor) {
      monitor.verboseLogging = verboseLogging;
      monitor.onStop = ^(Monitor *stoppedMonitor) {
        AppDelegate *strongSelf = weakSelf;
        if (strongSelf) {
          [strongSelf->monitors removeObject:stoppedMonitor];
        }
      };
      [monitors addObject:monitor];
      [monitor start];
    }
  }
}

- (void)stopAllMonitors {
  NSArray<Monitor *> *existing = [monitors copy];
  [monitors removeAllObjects];
  for (Monitor *monitor in existing) {
    monitor.onStop = nil;
    [monitor stop];
  }
}

- (void)watchConfigFile {
  if (configWatcher) {
    dispatch_source_cancel(configWatcher);
    configWatcher = nil;
  }
  if (!configPath) {
    return;
  }

  int fd = open([configPath fileSystemRepresentation], O_EVTONLY);
  if (fd < 0) {
    NSLog(@"Warning: Unable to watch config file %@ for hot-reload.",
          configPath);
    return;
  }

  dispatch_source_t source = dispatch_source_create(
      DISPATCH_SOURCE_TYPE_VNODE, (uintptr_t)fd,
      DISPATCH_VNODE_WRITE | DISPATCH_VNODE_RENAME | DISPATCH_VNODE_DELETE |
          DISPATCH_VNODE_ATTRIB,
      dispatch_get_main_queue());

  __weak AppDelegate *weakSelf = self;
  dispatch_source_set_event_handler(source, ^{
    AppDelegate *strongSelf = weakSelf;
    if (!strongSelf) {
      return;
    }
    unsigned long flags = dispatch_source_get_data(source);
    BOOL needsRewatch =
        (flags & (DISPATCH_VNODE_RENAME | DISPATCH_VNODE_DELETE)) != 0;
    [strongSelf scheduleConfigReload:needsRewatch];
  });

  dispatch_source_set_cancel_handler(source, ^{
    close(fd);
  });

  configWatcher = source;
  dispatch_resume(source);
}

- (void)scheduleConfigReload:(BOOL)needsRewatch {
  if (pendingReload) {
    dispatch_block_cancel(pendingReload);
    pendingReload = nil;
  }

  __weak AppDelegate *weakSelf = self;
  dispatch_block_t block = dispatch_block_create(0, ^{
    AppDelegate *strongSelf = weakSelf;
    if (!strongSelf) {
      return;
    }
    strongSelf->pendingReload = nil;
    if (needsRewatch) {
      [strongSelf watchConfigFile];
    }
    [strongSelf reloadConfig];
  });
  pendingReload = block;

  // Debounce rapid writes / atomic rename saves
  dispatch_after(
      dispatch_time(DISPATCH_TIME_NOW, (int64_t)(250 * NSEC_PER_MSEC)),
      dispatch_get_main_queue(), block);
}

- (void)reloadConfig {
  NSError *error = nil;
  NSArray *monitorConfigs = [ConfigLoader loadConfigFromFile:configPath
                                                       error:&error];
  if (!monitorConfigs) {
    NSLog(@"Hot-reload skipped: failed to load %@: %@", configPath, error);
    return;
  }

  NSLog(@"Hot-reloading %lu monitors from %@",
        (unsigned long)monitorConfigs.count, configPath);
  [self stopAllMonitors];
  [self startMonitors:monitorConfigs];
}

@end
