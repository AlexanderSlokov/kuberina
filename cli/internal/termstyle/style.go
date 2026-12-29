// Package termstyle provides Terraform-style semantic ANSI colors for terminal output.
//
// Colors are active only when the destination writer is an interactive character device,
// --no-color is false, NO_COLOR is unset or empty, and TERM is not "dumb".
package termstyle

import (
	"io"
	"os"
)

// Palette wraps text in ANSI escape codes when Color is true.
type Palette struct {
	Color bool
}

// ForWriter builds a Palette for w, checking TTY status, NO_COLOR, and TERM.
//
// Example:
//
//	p := termstyle.ForWriter(os.Stderr, false)
func ForWriter(w io.Writer, noColorFlag bool) Palette {
	return Palette{
		Color: ShouldEnableColor(
			noColorFlag,
			isTerminalWriter(w),
			os.Getenv("NO_COLOR") != "",
			os.Getenv("TERM"),
		),
	}
}

// ShouldEnableColor reports whether ANSI colors should be emitted.
//
// Example:
//
//	ok := termstyle.ShouldEnableColor(false, true, false, "xterm-256color")
func ShouldEnableColor(noColorFlag, isTTY, noColorEnv bool, term string) bool {
	if noColorFlag || !isTTY || noColorEnv {
		return false
	}
	return term != "dumb"
}

func isTerminalWriter(w io.Writer) bool {
	f, ok := w.(*os.File)
	if !ok {
		return false
	}
	info, err := f.Stat()
	if err != nil {
		return false
	}
	return (info.Mode() & os.ModeCharDevice) != 0
}

func (p Palette) wrap(code, text string) string {
	if !p.Color {
		return text
	}
	return code + text + "\x1b[0m"
}

// Bold formats text in bold.
func (p Palette) Bold(text string) string { return p.wrap("\x1b[1m", text) }

// Dim formats text in low-intensity dim style.
func (p Palette) Dim(text string) string { return p.wrap("\x1b[2m", text) }

// Green formats text in green (+ additions).
func (p Palette) Green(text string) string { return p.wrap("\x1b[32m", text) }

// BoldGreen formats text in bold green (feasible verdicts).
func (p Palette) BoldGreen(text string) string { return p.wrap("\x1b[1;32m", text) }

// Yellow formats text in yellow (~ in-place updates and warnings).
func (p Palette) Yellow(text string) string { return p.wrap("\x1b[33m", text) }

// BoldYellow formats text in bold yellow (warning verdicts).
func (p Palette) BoldYellow(text string) string { return p.wrap("\x1b[1;33m", text) }

// BoldRed formats text in bold red (! hard errors).
func (p Palette) BoldRed(text string) string { return p.wrap("\x1b[1;31m", text) }

// Cyan formats text in cyan (saved file paths).
func (p Palette) Cyan(text string) string { return p.wrap("\x1b[36m", text) }
