#import "monitor.h"
#import <Cocoa/Cocoa.h>

@interface Monitor ()
@property(atomic) BOOL isMenuOpen;
@end

@implementation Monitor {
  dispatch_queue_t monitorQueue;
  dispatch_source_t timer;
  NSStatusItem *statusItem;
  NSStatusBarButton *statusBarButton;
  NSMenu *statusMenu;
  // Command to run when menu is opened
  Command *menuOpenCommand;
  // Command to run when menu is closed
  Command *menuCloseCommand;
  // Last rendered JSON output to avoid redundant menu rebuilds / submenu flicker
  NSData *lastOutputData;
}

@synthesize command, name, interval, pauseWhenOpen, verboseLogging, isActive, onStop;

- (id)init {
  if (self = [super init]) {
    statusItem = [[NSStatusBar systemStatusBar]
        statusItemWithLength:NSVariableStatusItemLength];
    statusBarButton = statusItem.button;

    statusMenu = [NSMenu new];
    statusItem.menu = statusMenu;
    statusMenu.delegate = self;
  }
  return self;
}

- (id)initWithConfig:(NSDictionary *)config {
  if ([self init]) {
    NSString *nameStr = config[@"name"];
    NSString *commandStr = config[@"command"];
    NSArray *args = config[@"args"];
    NSNumber *intervalNum = config[@"interval"];
    NSLog(@"Initializing monitor with name %@, command %@ and interval %@",
          nameStr, commandStr, intervalNum);

    if (nameStr && [nameStr length] > 0) {
      self.name = nameStr;
    } else {
      NSLog(@"Invalid command name: %@", nameStr);
      return nil;
    }
    if (commandStr && [commandStr length] > 0) {
      self.command = [[Command alloc] initWithCommand:commandStr
                                            arguments:args];
    } else {
      NSLog(@"[%@] Invalid command path: %@", self.name, commandStr);
      return nil;
    }
    if (intervalNum && [intervalNum intValue] > 0) {
      self.interval = [intervalNum intValue];
    } else {
      NSLog(@"[%@] Invalid command interval: %@", self.name, intervalNum);
      return nil;
    }
    self.pauseWhenOpen = [config[@"pause_when_open"] boolValue];

    NSString *queueLabel =
        [NSString stringWithFormat:@"com.genmox.monitor.%@", self.name];
    monitorQueue =
        dispatch_queue_create([queueLabel UTF8String], DISPATCH_QUEUE_SERIAL);
  }
  return self;
}

- (void)start {
  NSLog(@"[%@] Starting monitor", self.name);
  self.isActive = YES;

  dispatch_async(monitorQueue, ^{
    if (self->timer != nil) {
      return;
    }
    self->timer = dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER, 0, 0,
                                         self->monitorQueue);
    uint64_t intervalNs = (uint64_t)self.interval * NSEC_PER_SEC;
    dispatch_source_set_timer(self->timer, dispatch_time(DISPATCH_TIME_NOW, 0),
                              intervalNs, NSEC_PER_SEC / 10);
    __weak Monitor *weakSelf = self;
    dispatch_source_set_event_handler(self->timer, ^{
      [weakSelf monitorRoutine];
    });
    dispatch_resume(self->timer);
  });
}

- (void)stop {
  NSLog(@"[%@] Stopping monitor", self.name);
  self.isActive = NO;

  if (monitorQueue) {
    dispatch_async(monitorQueue, ^{
      if (self->timer) {
        dispatch_source_cancel(self->timer);
        self->timer = nil;
      }
    });
  }

  dispatch_async(dispatch_get_main_queue(), ^{
    if (self->statusItem) {
      [[NSStatusBar systemStatusBar] removeStatusItem:self->statusItem];
      self->statusItem = nil;
      self->statusBarButton = nil;
    }
    if (self.onStop) {
      self.onStop(self);
    }
  });
}

- (void)updateMonitorAction:(id)sender {
  [self refresh];
}

- (void)quitMonitorAction:(id)sender {
  [self stop];
}

- (void)refresh {
  if (!self.isActive || !monitorQueue) {
    return;
  }
  dispatch_async(monitorQueue, ^{
    [self monitorRoutine];
  });
}

- (void)monitorRoutine {
  if (!self.isActive) {
    return;
  }
  if (self.isMenuOpen && self.pauseWhenOpen) {
    return;
  }
  if (self.verboseLogging) {
    NSLog(@"[%@] Execute command: %@", self.name, [command description]);
  }
  NSData *commandOutput = [command execute];
  if (!self.isActive) {
    return;
  }
  if (commandOutput) {
    if (lastOutputData != nil && [commandOutput isEqualToData:lastOutputData]) {
      return;
    }
    if ([self parseCommandOutputInJSON:commandOutput] == 0) {
      lastOutputData = commandOutput;
    } else {
      NSLog(@"[%@] Command gives incorrect output.", self.name);
    }
  } else {
    NSLog(@"[%@] Command execution failed.", self.name);
  }
}

- (int)parseCommandOutputInJSON:(NSData *)jsonData {
  NSError *e = nil;
  id parsed = [NSJSONSerialization JSONObjectWithData:jsonData
                                              options:0
                                                error:&e];
  if (![parsed isKindOfClass:[NSDictionary class]]) {
    NSLog(@"[%@] JSON parse error: %@", self.name, e);
    return -1;
  }
  NSDictionary *jsonObject = (NSDictionary *)parsed;

  dispatch_async(dispatch_get_main_queue(), ^{
    if (!self.isActive || !self->statusBarButton) {
      return;
    }

    NSString *title = [jsonObject objectForKey:@"text"];
    if (![title isKindOfClass:[NSString class]]) {
      title = @"";
    }
    NSString *textColor = [jsonObject objectForKey:@"textcolor"];
    if ([textColor isKindOfClass:[NSString class]] && textColor.length > 0) {
      NSDictionary *attributes = @{
        NSForegroundColorAttributeName : [self colorFromHexString:textColor],
        NSFontAttributeName : [NSFont systemFontOfSize:[NSFont systemFontSize]]
      };
      NSAttributedString *attributedTitle =
          [[NSAttributedString alloc] initWithString:title
                                          attributes:attributes];
      self->statusBarButton.attributedTitle = attributedTitle;
    } else {
      self->statusBarButton.title = title;
    }

    NSString *imageSymbol = [jsonObject objectForKey:@"imagesymbol"];
    NSString *imagePath = [jsonObject objectForKey:@"image"];
    NSImage *image = nil;
    if ([imageSymbol isKindOfClass:[NSString class]] &&
        imageSymbol.length > 0) {
      image = [NSImage imageWithSystemSymbolName:imageSymbol
                        accessibilityDescription:@""];
    } else if ([imagePath isKindOfClass:[NSString class]] &&
               imagePath.length > 0) {
      image = [[NSImage alloc] initWithContentsOfFile:imagePath];
      if (image != nil && image.size.width > 0 && image.size.height > 0) {
        CGFloat maxDim = 16.0;
        CGFloat aspect = image.size.width / image.size.height;
        if (aspect >= 1.0) {
          image.size = NSMakeSize(maxDim, maxDim / aspect);
        } else {
          image.size = NSMakeSize(maxDim * aspect, maxDim);
        }
      }
    }
    if (image != nil) {
      image.template = YES;
    }
    self->statusBarButton.image = image;

    NSString *tooltip = [jsonObject objectForKey:@"tooltip"];
    self->statusBarButton.toolTip =
        [tooltip isKindOfClass:[NSString class]] ? tooltip : nil;

    [self->statusMenu removeAllItems];
    NSArray *menuObjs = [jsonObject objectForKey:@"menus"];
    if ([menuObjs isKindOfClass:[NSArray class]]) {
      NSArray<NSMenuItem *> *menuItems = [self getMenuItems:menuObjs];
      for (NSMenuItem *item in menuItems) {
        [self->statusMenu addItem:item];
      }
    }

    if ([self->statusMenu numberOfItems] > 0) {
      [self->statusMenu addItem:[NSMenuItem separatorItem]];
    }
    NSMenuItem *updateMenuItem =
        [[NSMenuItem alloc] initWithTitle:@"Refresh"
                                   action:@selector(updateMonitorAction:)
                            keyEquivalent:@"r"];
    [updateMenuItem setTarget:self];
    NSMenuItem *quitMenuItem =
        [[NSMenuItem alloc] initWithTitle:@"Quit"
                                   action:@selector(quitMonitorAction:)
                            keyEquivalent:@"q"];
    [quitMenuItem setTarget:self];
    [self->statusMenu addItem:updateMenuItem];
    [self->statusMenu addItem:quitMenuItem];
    [self->statusMenu update];

    id menuOpen = [jsonObject objectForKey:@"menuopen"];
    self->menuOpenCommand =
        menuOpen ? [[Command alloc] initWithJSONValue:menuOpen] : nil;

    id menuClose = [jsonObject objectForKey:@"menuclose"];
    self->menuCloseCommand =
        menuClose ? [[Command alloc] initWithJSONValue:menuClose] : nil;
  });

  return 0;
}

- (NSArray<NSMenuItem *> *)getMenuItems:(NSArray *)menuObjs {
  NSMutableArray<NSMenuItem *> *menuItems = [NSMutableArray array];
  for (id itemObj in menuObjs) {
    if (![itemObj isKindOfClass:[NSDictionary class]]) {
      continue;
    }
    NSDictionary *menuObj = (NSDictionary *)itemObj;
    id menuItemTitleObj = [menuObj objectForKey:@"text"];
    NSString *menuItemTitle =
        [menuItemTitleObj isKindOfClass:[NSString class]] ? menuItemTitleObj
                                                          : nil;
    NSArray *menuItemTitleSpans =
        [menuItemTitleObj isKindOfClass:[NSArray class]] ? menuItemTitleObj
                                                         : nil;
    NSString *menuItemTitleColor = [menuObj objectForKey:@"textcolor"];
    NSString *menuItemImageSymbol = [menuObj objectForKey:@"imagesymbol"];
    NSString *menuItemImagePath = [menuObj objectForKey:@"image"];
    NSString *menuItemImagePreview = [menuObj objectForKey:@"imagepreview"];
    NSString *menuItemImageColor = [menuObj objectForKey:@"imagecolor"];
    NSString *menuItemSubtitle = [menuObj objectForKey:@"subtext"];
    NSString *menuItemBadge = [menuObj objectForKey:@"badge"];
    NSString *menuItemTooltip = [menuObj objectForKey:@"tooltip"];
    id menuItemCommandValue = [menuObj objectForKey:@"click"];
    NSString *menuItemCopy = [menuObj objectForKey:@"copy"];
    NSString *menuItemKeyboard = [menuObj objectForKey:@"keyboard"];
    id menuItemChecked = [menuObj objectForKey:@"checked"];
    BOOL menuItemRefresh = [[menuObj objectForKey:@"refresh"] boolValue];
    NSArray *submenuObjs = [menuObj objectForKey:@"submenus"];
    BOOL isSectionHeader = [[menuObj objectForKey:@"sectionheader"] boolValue];

    NSMenuItem *menuItem = nil;
    if (menuItemTitle != nil && [menuItemTitle isEqualToString:@"-"]) {
      menuItem = [NSMenuItem separatorItem];
    } else if (isSectionHeader && menuItemTitle != nil &&
               menuItemTitle.length > 0) {
      menuItem = [NSMenuItem sectionHeaderWithTitle:menuItemTitle];
    } else if ([menuItemImagePreview isKindOfClass:[NSString class]] &&
               menuItemImagePreview.length > 0) {
      NSView *previewView = [self previewViewFromFile:menuItemImagePreview
                                              maxSize:NSMakeSize(240, 160)];
      if (previewView != nil) {
        menuItem = [[NSMenuItem alloc] initWithTitle:@""
                                              action:nil
                                       keyEquivalent:@""];
        menuItem.view = previewView;
      }
    } else if ((menuItemTitle != nil && menuItemTitle.length > 0) ||
               (menuItemTitleSpans != nil && menuItemTitleSpans.count > 0)) {
      NSString *keyEq =
          [menuItemKeyboard isKindOfClass:[NSString class]] ? menuItemKeyboard
                                                            : @"";
      NSArray *spans = menuItemTitleSpans;
      if (spans == nil && [menuItemTitleColor isKindOfClass:[NSString class]] &&
          menuItemTitleColor.length > 0) {
        spans = @[ @{@"text" : menuItemTitle, @"color" : menuItemTitleColor} ];
      }
      if (spans != nil) {
        NSString *plainTitle = @"";
        NSAttributedString *attributedTitle =
            [self attributedStringFromSpans:spans plainText:&plainTitle];
        if (plainTitle.length == 0) {
          continue;
        }
        menuItem = [[NSMenuItem alloc] initWithTitle:plainTitle
                                              action:nil
                                       keyEquivalent:keyEq];
        menuItem.attributedTitle = attributedTitle;
      } else {
        menuItem = [[NSMenuItem alloc] initWithTitle:menuItemTitle
                                              action:nil
                                       keyEquivalent:keyEq];
      }

      NSImage *itemImage = nil;
      if ([menuItemImageSymbol isKindOfClass:[NSString class]] &&
          menuItemImageSymbol.length > 0) {
        NSImage *sym = [NSImage imageWithSystemSymbolName:menuItemImageSymbol
                                 accessibilityDescription:@""];
        if (sym != nil) {
          NSImageSymbolConfiguration *cfg = [NSImageSymbolConfiguration
              configurationWithPointSize:14.0
                                  weight:NSFontWeightMedium];
          if ([menuItemImageColor isKindOfClass:[NSString class]] &&
              menuItemImageColor.length > 0) {
            NSImageSymbolConfiguration *colorCfg = [NSImageSymbolConfiguration
                configurationWithHierarchicalColor:
                    [self colorFromHexString:menuItemImageColor]];
            cfg = [cfg configurationByApplyingConfiguration:colorCfg];
          }
          itemImage = [sym imageWithSymbolConfiguration:cfg];
        }
      } else if ([menuItemImagePath isKindOfClass:[NSString class]] &&
                 menuItemImagePath.length > 0) {
        itemImage = [self roundedImageFromFile:menuItemImagePath
                                          size:NSMakeSize(16, 16)
                                  cornerRadius:4.0];
      } else if ([menuItemImageColor isKindOfClass:[NSString class]] &&
                 menuItemImageColor.length > 0) {
        itemImage = [self swatchImageWithColor:[self colorFromHexString:menuItemImageColor]
                                          size:NSMakeSize(16, 16)
                                  cornerRadius:4.0];
      }
      if (itemImage != nil) {
        menuItem.image = itemImage;
#if defined(__MAC_OS_X_VERSION_MAX_ALLOWED) && __MAC_OS_X_VERSION_MAX_ALLOWED >= 270000
        if (@available(macOS 27.0, *)) {
          menuItem.preferredImageVisibility = NSMenuItemImageVisibilityVisible;
        }
#endif
      }
      if ([menuItemSubtitle isKindOfClass:[NSString class]] &&
          menuItemSubtitle.length > 0) {
        BOOL wasTruncated = NO;
        menuItem.subtitle = [self truncatedSubtitle:menuItemSubtitle
                                           maxWidth:270.0
                                          truncated:&wasTruncated];
        if (wasTruncated &&
            !([menuItemTooltip isKindOfClass:[NSString class]] &&
              menuItemTooltip.length > 0)) {
          menuItemTooltip = menuItemSubtitle;
        }
      }
      if ([menuItemBadge isKindOfClass:[NSString class]] &&
          menuItemBadge.length > 0) {
        menuItem.badge = [[NSMenuItemBadge alloc] initWithString:menuItemBadge];
      }
      if ([menuItemTooltip isKindOfClass:[NSString class]] &&
          menuItemTooltip.length > 0) {
        menuItem.toolTip = menuItemTooltip;
      }

      Command *menuCommand =
          [[Command alloc] initWithJSONValue:menuItemCommandValue];
      NSString *copyText =
          ([menuItemCopy isKindOfClass:[NSString class]] && menuItemCopy.length > 0)
              ? menuItemCopy
              : nil;
      if (menuCommand || copyText) {
        menuItem.target = self;
        menuItem.action = @selector(menuAction:);
        NSMutableDictionary *meta = [NSMutableDictionary dictionary];
        if (menuCommand) {
          meta[@"command"] = menuCommand;
        }
        if (copyText) {
          meta[@"copy"] = copyText;
        }
        meta[@"refresh"] = @(menuItemRefresh);
        menuItem.representedObject = [meta copy];
      }

      if (([menuItemChecked isKindOfClass:[NSString class]] &&
           [(NSString *)menuItemChecked caseInsensitiveCompare:@"true"] ==
               NSOrderedSame) ||
          ([menuItemChecked isKindOfClass:[NSNumber class]] &&
           [menuItemChecked boolValue])) {
        menuItem.state = NSControlStateValueOn;
      }

      BOOL hasSubmenu =
          [submenuObjs isKindOfClass:[NSArray class]] && submenuObjs.count > 0;
      if (hasSubmenu) {
        NSMenu *submenu = [NSMenu new];
        NSArray<NSMenuItem *> *submenuItems = [self getMenuItems:submenuObjs];
        for (NSMenuItem *item in submenuItems) {
          [submenu addItem:item];
        }
        menuItem.submenu = submenu;
      }

      if (!menuCommand && !copyText && !hasSubmenu) {
        menuItem.enabled = NO;
      }
    }

    if (menuItem) {
      [menuItems addObject:menuItem];
    }
  }
  return [menuItems copy];
}

- (void)menuAction:(id)sender {
  if (![sender isKindOfClass:[NSMenuItem class]]) {
    return;
  }
  NSDictionary *meta = ((NSMenuItem *)sender).representedObject;
  NSString *copyText = meta[@"copy"];
  if ([copyText isKindOfClass:[NSString class]] && copyText.length > 0) {
    NSPasteboard *pasteboard = [NSPasteboard generalPasteboard];
    [pasteboard clearContents];
    [pasteboard setString:copyText forType:NSPasteboardTypeString];
  }

  Command *menuCommand = meta[@"command"];
  BOOL shouldRefresh = [meta[@"refresh"] boolValue];
  if (!menuCommand) {
    if (shouldRefresh) {
      [self refresh];
    }
    return;
  }
  if (!monitorQueue) {
    return;
  }
  dispatch_async(monitorQueue, ^{
    [menuCommand execute];
    if (shouldRefresh) {
      if (self.verboseLogging) {
        NSLog(@"[%@] Refreshing after executing command", self.name);
      }
      [self monitorRoutine];
    }
  });
}

- (NSAttributedString *)attributedStringFromSpans:(NSArray *)spans
                                        plainText:(NSString **)outPlainText {
  NSMutableAttributedString *result = [[NSMutableAttributedString alloc] init];
  NSMutableString *plain = [NSMutableString string];
  NSFont *font = [NSFont menuFontOfSize:0];

  for (id obj in spans) {
    if (![obj isKindOfClass:[NSDictionary class]]) {
      continue;
    }
    NSDictionary *span = (NSDictionary *)obj;
    NSString *text = [span objectForKey:@"text"];
    if (![text isKindOfClass:[NSString class]] || text.length == 0) {
      continue;
    }
    [plain appendString:text];

    NSMutableDictionary *attrs =
        [NSMutableDictionary dictionaryWithObject:font
                                           forKey:NSFontAttributeName];
    NSString *colorHex = [span objectForKey:@"color"];
    if ([colorHex isKindOfClass:[NSString class]] && colorHex.length > 0) {
      attrs[NSForegroundColorAttributeName] =
          [self colorFromHexString:colorHex];
    }
    NSAttributedString *part =
        [[NSAttributedString alloc] initWithString:text attributes:attrs];
    [result appendAttributedString:part];
  }

  if (outPlainText != NULL) {
    *outPlainText = [plain copy];
  }
  return result;
}

- (NSColor *)colorFromHexString:(NSString *)hexString {
  NSString *colorString = [hexString
      stringByTrimmingCharactersInSet:[NSCharacterSet
                                          whitespaceAndNewlineCharacterSet]];
  if ([colorString hasPrefix:@"#"]) {
    colorString = [colorString substringFromIndex:1];
  }

  if (colorString.length == 0) {
    return [NSColor labelColor];
  } else if (colorString.length != 6 && colorString.length != 8) {
    NSLog(@"[%@] Invalid hex color: %@", self.name, colorString);
    return [NSColor labelColor];
  }

  unsigned int r = 0, g = 0, b = 0, a = 255;
  [[NSScanner scannerWithString:[colorString substringWithRange:NSMakeRange(0, 2)]]
      scanHexInt:&r];
  [[NSScanner scannerWithString:[colorString substringWithRange:NSMakeRange(2, 2)]]
      scanHexInt:&g];
  [[NSScanner scannerWithString:[colorString substringWithRange:NSMakeRange(4, 2)]]
      scanHexInt:&b];
  if (colorString.length == 8) {
    [[NSScanner
        scannerWithString:[colorString substringWithRange:NSMakeRange(6, 2)]]
        scanHexInt:&a];
  }

  return [NSColor colorWithCalibratedRed:(r / 255.0)
                                   green:(g / 255.0)
                                    blue:(b / 255.0)
                                   alpha:(a / 255.0)];
}

- (NSImage *)bitmapImageWithSize:(NSSize)size
                       drawBlock:(void (^)(NSRect rect))drawBlock {
  CGFloat scale = [[NSScreen mainScreen] backingScaleFactor];
  if (scale < 1.0) {
    scale = 2.0;
  }

  NSBitmapImageRep *rep = [[NSBitmapImageRep alloc]
      initWithBitmapDataPlanes:NULL
                    pixelsWide:(NSInteger)(size.width * scale)
                    pixelsHigh:(NSInteger)(size.height * scale)
                 bitsPerSample:8
               samplesPerPixel:4
                      hasAlpha:YES
                      isPlanar:NO
                colorSpaceName:NSDeviceRGBColorSpace
                   bytesPerRow:0
                  bitsPerPixel:0];
  rep.size = size;

  [NSGraphicsContext saveGraphicsState];
  NSGraphicsContext *ctx =
      [NSGraphicsContext graphicsContextWithBitmapImageRep:rep];
  ctx.imageInterpolation = NSImageInterpolationHigh;
  [NSGraphicsContext setCurrentContext:ctx];
  drawBlock(NSMakeRect(0, 0, size.width, size.height));
  [NSGraphicsContext restoreGraphicsState];

  NSImage *result = [[NSImage alloc] initWithSize:size];
  [result addRepresentation:rep];
  result.template = NO;
  return result;
}

- (NSImage *)swatchImageWithColor:(NSColor *)color
                             size:(NSSize)size
                     cornerRadius:(CGFloat)cornerRadius {
  return [self bitmapImageWithSize:size
                         drawBlock:^(NSRect rect) {
                           [color setFill];
                           [[NSBezierPath bezierPathWithRoundedRect:rect
                                                            xRadius:cornerRadius
                                                            yRadius:cornerRadius]
                               fill];
                           [[[NSColor labelColor] colorWithAlphaComponent:0.22]
                               setStroke];
                           NSBezierPath *border = [NSBezierPath
                               bezierPathWithRoundedRect:NSInsetRect(rect, 0.5, 0.5)
                                                 xRadius:cornerRadius - 0.5
                                                 yRadius:cornerRadius - 0.5];
                           border.lineWidth = 1.0;
                           [border stroke];
                         }];
}

- (NSImage *)roundedImageFromFile:(NSString *)path
                             size:(NSSize)size
                     cornerRadius:(CGFloat)cornerRadius {
  NSImage *src = [[NSImage alloc] initWithContentsOfFile:path];
  if (src == nil || src.size.width <= 0 || src.size.height <= 0) {
    return nil;
  }

  return [self bitmapImageWithSize:size
                         drawBlock:^(NSRect rect) {
                           [[NSBezierPath bezierPathWithRoundedRect:rect
                                                            xRadius:cornerRadius
                                                            yRadius:cornerRadius]
                               addClip];
                           // Aspect-fit so non-square logos don't stretch
                           CGFloat aspect = src.size.width / src.size.height;
                           NSRect drawRect = rect;
                           if (aspect > 1.0) {
                             CGFloat h = rect.size.width / aspect;
                             drawRect = NSMakeRect(0, (rect.size.height - h) / 2.0,
                                                   rect.size.width, h);
                           } else if (aspect < 1.0) {
                             CGFloat w = rect.size.height * aspect;
                             drawRect = NSMakeRect((rect.size.width - w) / 2.0, 0,
                                                   w, rect.size.height);
                           }
                           [src drawInRect:drawRect
                                  fromRect:NSZeroRect
                                 operation:NSCompositingOperationSourceOver
                                  fraction:1.0];
                         }];
}

- (NSString *)truncatedSubtitle:(NSString *)subtitle
                       maxWidth:(CGFloat)maxWidth
                      truncated:(BOOL *)truncated {
  if (truncated) {
    *truncated = NO;
  }
  NSString *singleLine = [[subtitle
      componentsSeparatedByCharactersInSet:[NSCharacterSet
                                               newlineCharacterSet]]
      componentsJoinedByString:@" "];
  NSDictionary *attrs = @{
    NSFontAttributeName :
        [NSFont systemFontOfSize:[NSFont smallSystemFontSize]]
  };
  if ([singleLine sizeWithAttributes:attrs].width <= maxWidth) {
    return singleLine;
  }

  NSString *ellipsis = @"…";
  NSUInteger lo = 0;
  NSUInteger hi = singleLine.length;
  while (lo < hi) {
    NSUInteger mid = (lo + hi + 1) / 2;
    NSString *prefix = [[singleLine substringToIndex:mid]
        stringByTrimmingCharactersInSet:[NSCharacterSet
                                            whitespaceCharacterSet]];
    NSString *candidate = [prefix stringByAppendingString:ellipsis];
    if ([candidate sizeWithAttributes:attrs].width <= maxWidth) {
      lo = mid;
    } else {
      hi = mid - 1;
    }
  }

  if (lo > 0 && lo < singleLine.length) {
    NSRange seq = [singleLine rangeOfComposedCharacterSequenceAtIndex:lo];
    if (seq.location < lo) {
      lo = seq.location;
    }
  }

  NSString *prefix = [[singleLine substringToIndex:lo]
      stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceCharacterSet]];
  if (truncated) {
    *truncated = YES;
  }
  return [prefix stringByAppendingString:ellipsis];
}

- (NSView *)previewViewFromFile:(NSString *)path maxSize:(NSSize)maxSize {
  NSImage *src = [[NSImage alloc] initWithContentsOfFile:path];
  if (src == nil || src.size.width <= 0 || src.size.height <= 0) {
    return nil;
  }

  CGFloat srcW = src.size.width;
  CGFloat srcH = src.size.height;
  CGFloat scale = MIN(1.0, MIN(maxSize.width / srcW, maxSize.height / srcH));
  CGFloat drawW = MAX(1.0, round(srcW * scale));
  CGFloat drawH = MAX(1.0, round(srcH * scale));
  NSSize imgSize = NSMakeSize(drawW, drawH);

  NSImage *rendered = [self
      bitmapImageWithSize:imgSize
                drawBlock:^(NSRect rect) {
                  [[NSBezierPath bezierPathWithRoundedRect:rect
                                                   xRadius:6.0
                                                   yRadius:6.0] addClip];
                  [src drawInRect:rect
                         fromRect:NSZeroRect
                        operation:NSCompositingOperationSourceOver
                         fraction:1.0];
                  [[[NSColor labelColor] colorWithAlphaComponent:0.18]
                      setStroke];
                  NSBezierPath *border = [NSBezierPath
                      bezierPathWithRoundedRect:NSInsetRect(rect, 0.5, 0.5)
                                        xRadius:5.5
                                        yRadius:5.5];
                  border.lineWidth = 1.0;
                  [border stroke];
                }];

  CGFloat padX = 12.0;
  CGFloat padY = 6.0;
  NSView *container = [[NSView alloc]
      initWithFrame:NSMakeRect(0, 0, drawW + padX * 2, drawH + padY * 2)];
  NSImageView *imageView =
      [[NSImageView alloc] initWithFrame:NSMakeRect(padX, padY, drawW, drawH)];
  imageView.image = rendered;
  imageView.imageScaling = NSImageScaleNone;
  imageView.autoresizingMask =
      NSViewMinXMargin | NSViewMaxXMargin | NSViewMinYMargin | NSViewMaxYMargin;
  [container addSubview:imageView];
  return container;
}

- (void)menuWillOpen:(NSMenu *)menu {
  self.isMenuOpen = YES;
  Command *cmd = menuOpenCommand;
  if (cmd && monitorQueue) {
    dispatch_async(monitorQueue, ^{
      NSLog(@"[%@] Executing menu open command: %@", self.name,
            [cmd description]);
      [cmd execute];
      [self monitorRoutine];
    });
  }
}

- (void)menuDidClose:(NSMenu *)menu {
  self.isMenuOpen = NO;
  Command *cmd = menuCloseCommand;
  if (cmd && monitorQueue) {
    dispatch_async(monitorQueue, ^{
      NSLog(@"[%@] Executing menu close command: %@", self.name,
            [cmd description]);
      [cmd execute];
      [self monitorRoutine];
    });
  }
}

@end

/* vim: set ft=objc: */
