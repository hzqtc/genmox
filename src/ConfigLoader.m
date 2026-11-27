#import "ConfigLoader.h"

@implementation ConfigLoader

+ (NSArray *)loadConfigFromFile:(NSString *)filePath error:(NSError **)error {
  NSError *localError = nil;
  NSData *data = [NSData dataWithContentsOfFile:filePath
                                        options:0
                                          error:&localError];
  if (!data) {
    NSLog(@"Error reading config file: %@", localError);
    if (error) {
      *error = localError;
    }
    return nil;
  }

  id config = [NSJSONSerialization JSONObjectWithData:data
                                              options:0
                                                error:&localError];
  if (!config) {
    NSLog(@"Error parsing JSON config: %@", localError);
    if (error) {
      *error = localError;
    }
    return nil;
  }

  if (![config isKindOfClass:[NSArray class]]) {
    NSLog(@"Config file root must be an array: %@", config);
    return nil;
  }

  return (NSArray *)config;
}

@end
