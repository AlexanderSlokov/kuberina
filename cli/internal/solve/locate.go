// Package solve locates and runs kuberina-engine, then verifies the resulting
// blueprint independently through cli/internal/check.
package solve

import (
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
)

const engineEnvVar = "KUBERINA_ENGINE"

// EngineBinaryName returns the platform executable name for kuberina-engine.
//
// Example:
//
//	name := solve.EngineBinaryName()
func EngineBinaryName() string {
	if runtime.GOOS == "windows" {
		return "kuberina-engine.exe"
	}
	return "kuberina-engine"
}

// DefaultLocateEngine resolves kuberina-engine using --engine, KUBERINA_ENGINE,
// the sibling directory of the kuberina binary, or PATH.
//
// Example:
//
//	path, err := solve.DefaultLocateEngine("")
func DefaultLocateEngine(flagPath string) (string, error) {
	selfPath, _ := os.Executable()
	return LocateEngine(flagPath, os.Getenv(engineEnvVar), selfPath, exec.LookPath, isRegularFile)
}

// LocateEngine resolves the kuberina-engine binary path with injected lookup dependencies.
//
// Example:
//
//	path, err := solve.LocateEngine("", "", "/usr/local/bin/kuberina", lookupFn, existsFn)
func LocateEngine(
	flagPath string,
	envPath string,
	selfExePath string,
	lookupPath func(string) (string, error),
	fileExists func(string) bool,
) (string, error) {
	if flagPath != "" {
		return requireExisting(flagPath, "--engine")
	}
	if envPath != "" {
		return requireExisting(envPath, engineEnvVar)
	}
	if sibling := siblingCandidate(selfExePath, EngineBinaryName()); sibling != "" && fileExists(sibling) {
		return sibling, nil
	}
	if found, err := lookupPath(EngineBinaryName()); err == nil {
		return found, nil
	}
	return "", fmt.Errorf(
		"kuberina-engine not found; set --engine, set %s, place %s next to kuberina, or add it to PATH",
		engineEnvVar, EngineBinaryName())
}

func requireExisting(path, source string) (string, error) {
	if !isRegularFile(path) {
		return "", fmt.Errorf("%s path %q does not exist or is a directory; expected an executable file", source, path)
	}
	return path, nil
}

func siblingCandidate(selfExePath, binaryName string) string {
	if selfExePath == "" {
		return ""
	}
	return filepath.Join(filepath.Dir(selfExePath), binaryName)
}

func isRegularFile(path string) bool {
	info, err := os.Stat(path)
	if err != nil {
		return false
	}
	return !info.IsDir()
}
