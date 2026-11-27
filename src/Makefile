CC = clang
CFLAGS = -fobjc-arc -Wall -Wextra
LDFLAGS = -framework Cocoa

SRC = $(wildcard *.m)
HDR = $(wildcard *.h)
OBJ = $(SRC:.m=.o)
TARGET = genmox

.PHONY: all debug release install clean

all: $(TARGET)

debug: CFLAGS += -g
debug: $(TARGET)

release: CFLAGS += -O2
release: $(TARGET)

$(TARGET): $(OBJ)
	$(CC) $(LDFLAGS) $^ -o $@

%.o: %.m $(HDR)
	$(CC) $(CFLAGS) -c $< -o $@

install: release
	mkdir -p ~/.local/bin
	cp $(TARGET) ~/.local/bin/$(TARGET)
	rm -f *.o $(TARGET)

clean:
	rm -f *.o $(TARGET)
