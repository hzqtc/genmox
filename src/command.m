#import "command.h"

@implementation Command

@synthesize name, args;

+ (NSArray<NSString *> *)parseLaunchString:(NSString *)launchString {
  NSMutableArray<NSString *> *tokens = [NSMutableArray array];
  NSMutableString *current = [NSMutableString string];
  BOOL inSingleQuote = NO;
  BOOL inDoubleQuote = NO;
  BOOL escaping = NO;
  BOOL hasToken = NO;

  for (NSUInteger i = 0; i < launchString.length; i++) {
    unichar c = [launchString characterAtIndex:i];
    if (escaping) {
      [current appendFormat:@"%C", c];
      escaping = NO;
      hasToken = YES;
    } else if (c == '\\' && !inSingleQuote) {
      escaping = YES;
      hasToken = YES;
    } else if (c == '\'' && !inDoubleQuote) {
      inSingleQuote = !inSingleQuote;
      hasToken = YES;
    } else if (c == '"' && !inSingleQuote) {
      inDoubleQuote = !inDoubleQuote;
      hasToken = YES;
    } else if ([[NSCharacterSet whitespaceAndNewlineCharacterSet]
                   characterIsMember:c] &&
               !inSingleQuote && !inDoubleQuote) {
      if (hasToken) {
        [tokens addObject:[current copy]];
        [current setString:@""];
        hasToken = NO;
      }
    } else {
      [current appendFormat:@"%C", c];
      hasToken = YES;
    }
  }
  if (hasToken) {
    [tokens addObject:[current copy]];
  }
  return tokens;
}

- (id)initWithLaunchString:(NSString *)launchString {
  if (![launchString isKindOfClass:[NSString class]] ||
      launchString.length == 0) {
    return nil;
  }
  NSArray<NSString *> *components = [Command parseLaunchString:launchString];
  if (components.count == 0) {
    return nil;
  }

  NSString *command = components[0];
  NSArray<NSString *> *arguments =
      (components.count > 1)
          ? [components subarrayWithRange:NSMakeRange(1, components.count - 1)]
          : @[];

  return [self initWithCommand:command arguments:arguments];
}

- (id)initWithJSONValue:(id)value {
  if ([value isKindOfClass:[NSString class]]) {
    return [self initWithLaunchString:(NSString *)value];
  }
  if ([value isKindOfClass:[NSArray class]]) {
    NSArray *arr = (NSArray *)value;
    if (arr.count == 0 || ![arr[0] isKindOfClass:[NSString class]]) {
      return nil;
    }
    NSMutableArray<NSString *> *arguments = [NSMutableArray array];
    for (NSUInteger i = 1; i < arr.count; i++) {
      if ([arr[i] isKindOfClass:[NSString class]]) {
        [arguments addObject:arr[i]];
      }
    }
    return [self initWithCommand:arr[0] arguments:arguments];
  }
  return nil;
}

- (id)initWithCommand:(NSString *)command
            arguments:(NSArray<NSString *> *)arguments {
  self = [super init];
  if (self) {
    self.name = command;
    self.args = arguments ?: @[];
    NSLog(@"Init command: %@ %@", self.name,
          [self.args componentsJoinedByString:@" "]);
  }
  return self;
}

- (NSData *)execute {
  if (name == nil || name.length == 0) {
    return nil;
  }

  NSTask *task = [[NSTask alloc] init];
  [task setLaunchPath:name];
  [task setArguments:args];

  // Explicitly set standard input to prevent tasks from unexpectedly
  // hanging by trying to read from an inherited stdin.
  [task setStandardInput:[NSFileHandle fileHandleWithNullDevice]];

  NSPipe *outputPipe = [NSPipe pipe];
  [task setStandardOutput:outputPipe];

  NSPipe *errorPipe = [NSPipe pipe];
  [task setStandardError:errorPipe];

  NSFileHandle *outputReadHandle = [outputPipe fileHandleForReading];
  NSFileHandle *errorReadHandle = [errorPipe fileHandleForReading];
  NSFileHandle *outputWriteHandle = [outputPipe fileHandleForWriting];
  NSFileHandle *errorWriteHandle = [errorPipe fileHandleForWriting];

  NSError *error = nil;
  if (![task launchAndReturnError:&error]) {
    NSLog(@"Command '%@' execute failed: %@", self, error);
    [outputReadHandle closeFile];
    [errorReadHandle closeFile];
    [outputWriteHandle closeFile];
    [errorWriteHandle closeFile];
    return nil;
  }

  // Close the write ends of the pipes in the parent process so EOF is delivered
  // once the child exits.
  [outputWriteHandle closeFile];
  [errorWriteHandle closeFile];

  // Drain stderr concurrently to avoid pipe buffer deadlocks when a child
  // writes extensively to both stdout and stderr.
  __block NSData *errorData = nil;
  dispatch_group_t group = dispatch_group_create();
  dispatch_group_async(
      group, dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
        errorData = [errorReadHandle readDataToEndOfFile];
        [errorReadHandle closeFile];
      });

  NSData *outputData = [outputReadHandle readDataToEndOfFile];
  [outputReadHandle closeFile];

  dispatch_group_wait(group, DISPATCH_TIME_FOREVER);
  [task waitUntilExit];

  if ([task terminationStatus] != 0) {
    NSLog(@"Command '%@' exited with status %d", self,
          [task terminationStatus]);
  }
  if ([errorData length] > 0) {
    NSString *errorString =
        [[NSString alloc] initWithData:errorData encoding:NSUTF8StringEncoding];
    NSLog(@"Command '%@' stderr: %@", self, errorString);
  }

  return outputData;
}

- (NSString *)description {
  return [[@[ self.name ] arrayByAddingObjectsFromArray:self.args]
      componentsJoinedByString:@" "];
}

@end

/* vim: set ft=objc: */
