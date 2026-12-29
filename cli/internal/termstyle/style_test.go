package termstyle

import (
	"bytes"
	"testing"
)

func TestShouldEnableColorChecksTTYAndOptOuts(t *testing.T) {
	if !ShouldEnableColor(false, true, false, "xterm-256color") {
		t.Fatal("expected color enabled on interactive xterm without opt-out")
	}
	if ShouldEnableColor(true, true, false, "xterm-256color") {
		t.Fatal("expected --no-color to disable color")
	}
	if ShouldEnableColor(false, false, false, "xterm-256color") {
		t.Fatal("expected non-TTY stream to disable color")
	}
	if ShouldEnableColor(false, true, true, "xterm-256color") {
		t.Fatal("expected NO_COLOR env to disable color")
	}
	if ShouldEnableColor(false, true, false, "dumb") {
		t.Fatal("expected TERM=dumb to disable color")
	}
}

func TestForWriterDisablesColorOnBuffer(t *testing.T) {
	var buf bytes.Buffer
	p := ForWriter(&buf, false)
	if p.Color {
		t.Fatal("bytes.Buffer is not a TTY; expected Color=false")
	}
	if got := p.Green("+"); got != "+" {
		t.Fatalf("got %q; expected plain \"+\"", got)
	}
}

func TestPaletteWrapsWhenColorIsTrue(t *testing.T) {
	p := Palette{Color: true}
	if got := p.Green("+"); got != "\x1b[32m+\x1b[0m" {
		t.Fatalf("got %q; expected ANSI green", got)
	}
}
