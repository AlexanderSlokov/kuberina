//! Semantic ANSI terminal styling with `--no-color` and `NO_COLOR` support.
//!
//! Colors are enabled only when writing to an interactive terminal, `--no-color` is
//! false, `NO_COLOR` is unset or empty, and `TERM` is not `"dumb"`.

use std::io::IsTerminal;

/// Semantic text styles modelled on Terraform's terminal hierarchy.
#[derive(Debug, Clone, Copy)]
pub struct Palette {
    color: bool,
}

impl Palette {
    /// Detect whether stdout should emit ANSI escape codes.
    ///
    /// ```
    /// use std::io::stdout;
    /// // Plain palette emits zero escape sequences:
    /// ```
    pub fn for_stdout(no_color_flag: bool) -> Self {
        let no_color_env = std::env::var_os("NO_COLOR").is_some_and(|v| !v.is_empty());
        let term = std::env::var("TERM").ok();
        let is_tty = std::io::stdout().is_terminal();
        Self::new(should_enable_color(
            no_color_flag,
            is_tty,
            no_color_env,
            term.as_deref(),
        ))
    }

    /// Return a palette with ANSI colors explicitly enabled or disabled.
    pub const fn new(color: bool) -> Self {
        Self { color }
    }

    pub fn bold(&self, text: &str) -> String {
        self.wrap("\x1b[1m", text)
    }

    pub fn dim(&self, text: &str) -> String {
        self.wrap("\x1b[2m", text)
    }

    pub fn green(&self, text: &str) -> String {
        self.wrap("\x1b[32m", text)
    }

    pub fn bold_green(&self, text: &str) -> String {
        self.wrap("\x1b[1;32m", text)
    }

    pub fn yellow(&self, text: &str) -> String {
        self.wrap("\x1b[33m", text)
    }

    pub fn bold_yellow(&self, text: &str) -> String {
        self.wrap("\x1b[1;33m", text)
    }

    pub fn bold_red(&self, text: &str) -> String {
        self.wrap("\x1b[1;31m", text)
    }

    pub fn cyan(&self, text: &str) -> String {
        self.wrap("\x1b[36m", text)
    }

    fn wrap(&self, code: &str, text: &str) -> String {
        if !self.color {
            return text.to_string();
        }
        format!("{code}{text}\x1b[0m")
    }
}

/// Pure policy check for enabling ANSI colors, separated from OS handles for unit testing.
pub fn should_enable_color(
    no_color_flag: bool,
    is_tty: bool,
    no_color_env_set: bool,
    term: Option<&str>,
) -> bool {
    if no_color_flag || !is_tty || no_color_env_set {
        return false;
    }
    term != Some("dumb")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn color_requires_tty_and_no_opt_out() {
        assert!(should_enable_color(
            false,
            true,
            false,
            Some("xterm-256color")
        ));
        assert!(!should_enable_color(
            true,
            true,
            false,
            Some("xterm-256color")
        ));
        assert!(!should_enable_color(
            false,
            false,
            false,
            Some("xterm-256color")
        ));
        assert!(!should_enable_color(
            false,
            true,
            true,
            Some("xterm-256color")
        ));
        assert!(!should_enable_color(false, true, false, Some("dumb")));
    }

    #[test]
    fn plain_palette_emits_no_escape_codes() {
        let p = Palette::new(false);
        assert_eq!(p.green("+"), "+");
        assert_eq!(p.bold_red("Error:"), "Error:");
    }

    #[test]
    fn colored_palette_wraps_with_ansi_reset() {
        let p = Palette::new(true);
        assert_eq!(p.green("+"), "\x1b[32m+\x1b[0m");
        assert_eq!(p.bold("gpu-a"), "\x1b[1mgpu-a\x1b[0m");
    }
}
