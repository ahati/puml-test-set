#!/usr/bin/env python3
"""
PlantUML Rust Golden Test Runner

A comprehensive test runner for validating PlantUML Rust implementation
against the reference Java implementation.
"""

import argparse
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from xml.etree import ElementTree as ET

import yaml

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)


@dataclass
class Config:
    """Configuration for the test runner."""

    plantuml_jar: str = "/usr/share/plantuml/plantuml.jar"
    rust_binary: str = "../target/release/plantuml-rust"
    golden_dir: str = "./golden"
    build_dir: str = "./build"
    test_output: str = "./build/test"
    reports_dir: str = "./build/test/reports"
    diagram_types: list[str] = field(default_factory=lambda: [
        "activity", "class", "sequence", "state", "usecase",
        "component", "deployment", "object", "timing", "ditaa",
        "gantt", "json", "mindmap", "network", "yaml", "preprocessor"
    ])
    java_headless: bool = True
    jvm_options: list[str] = field(default_factory=lambda: ["-Xmx1024m", "-Dfile.encoding=UTF-8"])
    plantuml_options: list[str] = field(default_factory=lambda: ["-tsvg", "-charset", "UTF-8"])
    comparison_tolerance: float = 0.001
    normalize_whitespace: bool = True
    ignore_attributes: list[str] = field(default_factory=lambda: ["width", "height", "viewBox"])
    ignore_elements: list[str] = field(default_factory=list)
    ignore_text: bool = False
    sort_attributes: bool = True
    fail_fast: bool = False
    parallel: bool = False
    workers: int = 4
    timeout: int = 30
    retry_count: int = 0
    samples_repo_url: str = "https://github.com/plantuml/plantuml"
    samples_branch: str = "master"
    samples_max_per_type: int = 10

    @classmethod
    def from_yaml(cls, path: Path) -> "Config":
        """Load configuration from YAML file."""
        if not path.exists():
            logger.warning(f"Config file not found: {path}, using defaults")
            return cls()

        with open(path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}

        paths = data.get("paths", {})
        java_config = data.get("java", {})
        plantuml_config = data.get("plantuml", {})
        comparison = data.get("comparison", {})
        execution = data.get("execution", {})
        samples = data.get("samples", {})

        return cls(
            plantuml_jar=paths.get("plantuml_jar", cls.plantuml_jar),
            rust_binary=paths.get("rust_binary", cls.rust_binary),
            golden_dir=paths.get("golden_dir", cls.golden_dir),
            build_dir=paths.get("build_dir", cls.build_dir),
            test_output=paths.get("test_output", cls.test_output),
            reports_dir=paths.get("reports_dir", cls.reports_dir),
            diagram_types=data.get("diagram_types", ["activity", "class", "sequence", "state", "usecase", "component", "deployment", "object", "timing", "ditaa", "gantt", "json", "mindmap", "network", "yaml", "preprocessor"]),
            java_headless=java_config.get("headless", cls.java_headless),
            jvm_options=java_config.get("jvm_options", ["-Xmx1024m", "-Dfile.encoding=UTF-8"]),
            plantuml_options=plantuml_config.get("options", ["-tsvg", "-charset", "UTF-8"]),
            comparison_tolerance=comparison.get("tolerance", cls.comparison_tolerance),
            normalize_whitespace=comparison.get("normalize_whitespace", cls.normalize_whitespace),
            ignore_attributes=comparison.get("ignore_attributes", ["width", "height", "viewBox"]),
            ignore_elements=comparison.get("ignore_elements", []),
            ignore_text=comparison.get("ignore_text", cls.ignore_text),
            sort_attributes=comparison.get("sort_attributes", cls.sort_attributes),
            fail_fast=execution.get("fail_fast", cls.fail_fast),
            parallel=execution.get("parallel", cls.parallel),
            workers=execution.get("workers", cls.workers),
            timeout=execution.get("timeout", cls.timeout),
            retry_count=execution.get("retry_count", cls.retry_count),
            samples_repo_url=samples.get("repo_url", cls.samples_repo_url),
            samples_branch=samples.get("branch", cls.samples_branch),
            samples_max_per_type=samples.get("max_per_type", cls.samples_max_per_type),
        )


@dataclass
class TestResult:
    """Result of a single test comparison."""
    name: str
    test_type: str
    status: str  # "passed", "failed", "skipped", "error"
    duration_ms: float = 0.0
    message: str = ""
    diff: Optional[str] = None


@dataclass
class TestReport:
    """Complete test report."""
    timestamp: str
    summary: dict[str, int]
    results: list[TestResult]

    def to_dict(self) -> dict[str, Any]:
        """Convert report to dictionary for JSON serialization."""
        return {
            "timestamp": self.timestamp,
            "summary": self.summary,
            "results": [
                {
                    "name": r.name,
                    "type": r.test_type,
                    "status": r.status,
                    "duration_ms": r.duration_ms,
                    "message": r.message,
                    **({"diff": r.diff} if r.diff else {}),
                }
                for r in self.results
            ],
        }


class SVGComparator:
    """Compare SVG files for semantic equivalence."""

    def __init__(self, config: Config):
        self.config = config

    def normalize_svg(self, content: str) -> str:
        """Normalize SVG content for comparison."""
        if self.config.normalize_whitespace:
            content = re.sub(r"\s+", " ", content)
            content = re.sub(r">\s+<", "><", content)

        # Remove XML declaration and doctype
        content = re.sub(r"<\?xml[^>]*\?>", "", content)
        content = re.sub(r"<!DOCTYPE[^>]*>", "", content)

        # Remove comments
        content = re.sub(r"<!--.*?-->", "", content, flags=re.DOTALL)

        return content.strip()

    def parse_svg(self, content: str) -> ET.Element:
        """Parse SVG content into an XML element tree."""
        # Register SVG namespace
        ET.register_namespace("", "http://www.w3.org/2000/svg")
        ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
        
        normalized = self.normalize_svg(content)
        return ET.fromstring(normalized.encode("utf-8"))

    def filter_element(self, elem: ET.Element) -> None:
        """Remove ignored attributes and elements from an element."""
        # Remove ignored attributes
        for attr in self.config.ignore_attributes:
            if attr in elem.attrib:
                del elem.attrib[attr]

        # Process children
        children_to_remove = []
        for child in elem:
            # Remove ignored elements
            tag = child.tag.split("}")[-1]  # Strip namespace
            if tag in self.config.ignore_elements:
                children_to_remove.append(child)
            else:
                self.filter_element(child)

        for child in children_to_remove:
            elem.remove(child)

        # Sort attributes if enabled
        if self.config.sort_attributes:
            sorted_attrs = sorted(elem.attrib.items())
            elem.attrib.clear()
            elem.attrib.update(sorted_attrs)

    def compare_files(self, expected_path: Path, actual_path: Path) -> tuple[bool, str]:
        """
        Compare two SVG files.
        Returns (is_equal, diff_message).
        """
        try:
            expected_content = expected_path.read_text(encoding="utf-8")
            actual_content = actual_path.read_text(encoding="utf-8")
        except Exception as e:
            return False, f"Failed to read files: {e}"

        try:
            expected_root = self.parse_svg(expected_content)
            actual_root = self.parse_svg(actual_content)
        except ET.ParseError as e:
            return False, f"Failed to parse SVG: {e}"

        # Filter both trees
        self.filter_element(expected_root)
        self.filter_element(actual_root)

        # Convert back to strings for comparison
        expected_str = ET.tostring(expected_root, encoding="unicode")
        actual_str = ET.tostring(actual_root, encoding="unicode")

        if expected_str == actual_str:
            return True, ""

        # Generate diff
        diff = self._generate_diff(expected_str, actual_str)
        return False, diff

    def _generate_diff(self, expected: str, actual: str) -> str:
        """Generate a simple diff between two strings."""
        expected_lines = expected.split(">")
        actual_lines = actual.split(">")

        diff_lines = []
        for i, (exp, act) in enumerate(zip(expected_lines, actual_lines)):
            if exp != act:
                diff_lines.append(f"Line {i}:")
                diff_lines.append(f"  Expected: {exp}>")
                diff_lines.append(f"  Actual:   {act}>")

        # Check for extra lines
        if len(expected_lines) != len(actual_lines):
            diff_lines.append(f"Length difference: expected {len(expected_lines)}, actual {len(actual_lines)}")

        return "\n".join(diff_lines) if diff_lines else "Differences exist but diff is empty"


class PlantUMLRunner:
    """Main runner for PlantUML golden tests."""

    def __init__(self, config_path: Optional[Path] = None):
        self.base_dir = Path(__file__).parent.resolve()
        self.config_path = config_path or self.base_dir / "config.yaml"
        self.config = Config.from_yaml(self.config_path)
        self.comparator = SVGComparator(self.config)

    def _get_java_cmd(self) -> list[str]:
        """Build the Java command for running PlantUML."""
        cmd = ["java"]
        
        if self.config.java_headless:
            cmd.append("-Djava.awt.headless=true")
        
        cmd.extend(self.config.jvm_options)
        cmd.extend(["-jar", self.config.plantuml_jar])
        cmd.extend(self.config.plantuml_options)
        
        return cmd

    def _get_type_dirs(self, diagram_type: Optional[str] = None) -> list[tuple[str, Path, Path]]:
        """Get list of (type_name, inputs_dir, expected_dir) tuples."""
        golden_dir = self.base_dir / self.config.golden_dir
        types_to_process = [diagram_type] if diagram_type else self.config.diagram_types
        
        result = []
        for t in types_to_process:
            inputs_dir = golden_dir / t / "inputs"
            expected_dir = golden_dir / t / "expected"
            if inputs_dir.exists():
                result.append((t, inputs_dir, expected_dir))
        
        return result

    def generate(self, diagram_type: Optional[str] = None, verbose: bool = False) -> bool:
        """
        Generate expected SVGs from PlantUML sources using Java PlantUML.
        Returns True if successful.
        """
        logger.info("Generating expected SVGs from PlantUML sources...")
        
        type_dirs = self._get_type_dirs(diagram_type)
        if not type_dirs:
            logger.warning("No diagram types found to process")
            return False

        java_cmd = self._get_java_cmd()
        total_generated = 0
        errors = []

        for type_name, inputs_dir, expected_dir in type_dirs:
            logger.info(f"Processing {type_name} diagrams...")
            
            expected_dir.mkdir(parents=True, exist_ok=True)
            
            puml_files = list(inputs_dir.glob("*.puml")) + list(inputs_dir.glob("*.pu"))
            
            if not puml_files:
                if verbose:
                    logger.info(f"  No .puml files found in {inputs_dir}")
                continue

            for puml_file in puml_files:
                output_file = expected_dir / f"{puml_file.stem}.svg"
                
                cmd = java_cmd + [
                    "-o", str(expected_dir),
                    str(puml_file)
                ]
                
                if verbose:
                    logger.info(f"  Generating: {puml_file.name} -> {output_file.name}")
                
                try:
                    result = subprocess.run(
                        cmd,
                        capture_output=True,
                        text=True,
                        timeout=self.config.timeout,
                        cwd=str(self.base_dir),
                    )
                    
                    if result.returncode != 0:
                        error_msg = f"Failed to generate {puml_file.name}: {result.stderr}"
                        logger.error(error_msg)
                        errors.append(error_msg)
                    else:
                        total_generated += 1
                        
                except subprocess.TimeoutExpired:
                    error_msg = f"Timeout generating {puml_file.name}"
                    logger.error(error_msg)
                    errors.append(error_msg)
                except Exception as e:
                    error_msg = f"Error generating {puml_file.name}: {e}"
                    logger.error(error_msg)
                    errors.append(error_msg)

        logger.info(f"Generated {total_generated} SVG files")
        
        if errors:
            logger.error(f"Encountered {len(errors)} errors during generation")
            return False
        
        return True

    def compare(
        self,
        diagram_type: Optional[str] = None,
        verbose: bool = False,
        fail_fast: bool = False,
    ) -> TestReport:
        """
        Compare Rust-generated SVGs against expected SVGs.
        Returns a TestReport with results.
        """
        logger.info("Comparing Rust-generated SVGs against expected...")
        
        type_dirs = self._get_type_dirs(diagram_type)
        if not type_dirs:
            logger.warning("No diagram types found to process")

        results: list[TestResult] = []
        passed = 0
        failed = 0
        skipped = 0
        errors = 0

        build_test_dir = self.base_dir / self.config.test_output

        for type_name, inputs_dir, expected_dir in type_dirs:
            if verbose:
                logger.info(f"Comparing {type_name} diagrams...")
            
            puml_files = list(inputs_dir.glob("*.puml")) + list(inputs_dir.glob("*.pu"))
            
            for puml_file in puml_files:
                test_name = f"{type_name}/{puml_file.stem}"
                expected_svg = expected_dir / f"{puml_file.stem}.svg"
                actual_svg = build_test_dir / type_name / f"{puml_file.stem}.svg"
                
                start_time = time.time()
                
                if not expected_svg.exists():
                    result = TestResult(
                        name=test_name,
                        test_type=type_name,
                        status="skipped",
                        duration_ms=(time.time() - start_time) * 1000,
                        message="Expected SVG not found",
                    )
                    skipped += 1
                elif not actual_svg.exists():
                    result = TestResult(
                        name=test_name,
                        test_type=type_name,
                        status="skipped",
                        duration_ms=(time.time() - start_time) * 1000,
                        message="Actual SVG not found (run Rust implementation first)",
                    )
                    skipped += 1
                else:
                    is_equal, diff = self.comparator.compare_files(expected_svg, actual_svg)
                    
                    if is_equal:
                        result = TestResult(
                            name=test_name,
                            test_type=type_name,
                            status="passed",
                            duration_ms=(time.time() - start_time) * 1000,
                        )
                        passed += 1
                        if verbose:
                            logger.info(f"  PASS: {test_name}")
                    else:
                        result = TestResult(
                            name=test_name,
                            test_type=type_name,
                            status="failed",
                            duration_ms=(time.time() - start_time) * 1000,
                            message="SVG content differs",
                            diff=diff[:1000] if diff else None,  # Truncate diff
                        )
                        failed += 1
                        logger.error(f"  FAIL: {test_name}")
                        
                        if fail_fast:
                            logger.error("Stopping on first failure")
                            break
                
                results.append(result)
                
                if fail_fast and failed > 0:
                    break
            
            if fail_fast and failed > 0:
                break

        report = TestReport(
            timestamp=datetime.now(timezone.utc).isoformat(),
            summary={
                "total": len(results),
                "passed": passed,
                "failed": failed,
                "skipped": skipped,
                "errors": errors,
            },
            results=results,
        )
        
        return report

    def test(
        self,
        diagram_type: Optional[str] = None,
        verbose: bool = False,
        fail_fast: bool = False,
        output_dir: Optional[str] = None,
    ) -> int:
        """
        Run full test pipeline: generate + compare + report.
        Returns exit code (0 for success, non-zero for failure).
        """
        logger.info("Running full test pipeline...")
        
        # Generate expected SVGs
        if not self.generate(diagram_type, verbose):
            logger.error("Generation phase failed")
            return 1
        
        # Run comparison
        report = self.compare(diagram_type, verbose, fail_fast)
        
        # Save report
        reports_dir = Path(output_dir) if output_dir else self.base_dir / self.config.reports_dir
        reports_dir.mkdir(parents=True, exist_ok=True)
        
        report_file = reports_dir / f"test-report-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
        with open(report_file, "w", encoding="utf-8") as f:
            json.dump(report.to_dict(), f, indent=2)
        
        logger.info(f"Report saved to: {report_file}")
        
        # Print summary
        logger.info(f"\n{'='*60}")
        logger.info("TEST SUMMARY")
        logger.info(f"{'='*60}")
        logger.info(f"Total:   {report.summary['total']}")
        logger.info(f"Passed:  {report.summary['passed']}")
        logger.info(f"Failed:  {report.summary['failed']}")
        logger.info(f"Skipped: {report.summary['skipped']}")
        logger.info(f"{'='*60}")
        
        if report.summary["failed"] > 0:
            logger.error("Some tests failed")
            return 1
        
        logger.info("All tests passed!")
        return 0

    def fetch_samples(
        self,
        diagram_type: Optional[str] = None,
        count: int = 10,
        verbose: bool = False,
    ) -> bool:
        """
        Fetch sample diagrams from PlantUML repository.
        Returns True if successful.
        """
        logger.info("Fetching sample diagrams from PlantUML repository...")
        
        # Clone or update the repository
        repo_dir = self.base_dir / "build" / "plantuml-repo"
        
        if repo_dir.exists():
            logger.info("Updating existing repository...")
            subprocess.run(
                ["git", "fetch", "--all"],
                cwd=str(repo_dir),
                capture_output=True,
            )
            subprocess.run(
                ["git", "checkout", self.config.samples_branch],
                cwd=str(repo_dir),
                capture_output=True,
            )
            subprocess.run(
                ["git", "pull"],
                cwd=str(repo_dir),
                capture_output=True,
            )
        else:
            logger.info("Cloning PlantUML repository...")
            repo_dir.parent.mkdir(parents=True, exist_ok=True)
            result = subprocess.run(
                ["git", "clone", "--depth", "1", "--branch", self.config.samples_branch,
                 self.config.samples_repo_url, str(repo_dir)],
                capture_output=True,
            )
            
            if result.returncode != 0:
                logger.error(f"Failed to clone repository: {result.stderr}")
                return False

        # Find and copy sample files
        samples_dir = repo_dir / "test"
        golden_dir = self.base_dir / self.config.golden_dir
        
        types_to_process = [diagram_type] if diagram_type else self.config.diagram_types
        total_copied = 0

        for t in types_to_process:
            inputs_dir = golden_dir / t / "inputs"
            inputs_dir.mkdir(parents=True, exist_ok=True)
            
            # Search for relevant files
            patterns = [
                f"*{t}*.puml",
                f"*{t}*.pu",
                f"{t}*.puml",
            ]
            
            copied = 0
            for pattern in patterns:
                if copied >= count:
                    break
                    
                for puml_file in samples_dir.rglob(pattern):
                    if copied >= count:
                        break
                    
                    if puml_file.is_file():
                        dest_file = inputs_dir / f"sample_{puml_file.stem}.puml"
                        
                        # Avoid overwriting
                        counter = 1
                        while dest_file.exists():
                            dest_file = inputs_dir / f"sample_{puml_file.stem}_{counter}.puml"
                            counter += 1
                        
                        shutil.copy2(puml_file, dest_file)
                        if verbose:
                            logger.info(f"  Copied: {puml_file.name} -> {dest_file.name}")
                        
                        copied += 1
                        total_copied += 1
            
            if copied == 0 and verbose:
                logger.info(f"  No samples found for {t}")

        logger.info(f"Copied {total_copied} sample files")
        return True

    def init(self, repo_url: Optional[str] = None, verbose: bool = False) -> bool:
        """
        Initialize test infrastructure by cloning test repository.
        Returns True if successful.
        """
        logger.info("Initializing test infrastructure...")
        
        url = repo_url or self.config.samples_repo_url
        
        # Check if already initialized
        golden_dir = self.base_dir / self.config.golden_dir
        if golden_dir.exists() and any(golden_dir.iterdir()):
            logger.info("Test infrastructure already initialized")
            return True
        
        # Create directory structure
        for t in self.config.diagram_types:
            inputs_dir = golden_dir / t / "inputs"
            expected_dir = golden_dir / t / "expected"
            inputs_dir.mkdir(parents=True, exist_ok=True)
            expected_dir.mkdir(parents=True, exist_ok=True)
        
        logger.info("Created directory structure")
        
        # Optionally fetch samples
        if verbose:
            logger.info("Fetching initial samples...")
        self.fetch_samples(verbose=verbose)
        
        return True

    def clean(self, verbose: bool = False) -> bool:
        """
        Clean build directory.
        Returns True if successful.
        """
        build_dir = self.base_dir / self.config.build_dir
        
        if not build_dir.exists():
            logger.info("Build directory does not exist, nothing to clean")
            return True
        
        logger.info("Cleaning build directory...")
        
        # Keep .gitkeep
        gitkeep = build_dir / ".gitkeep"
        has_gitkeep = gitkeep.exists()
        
        # Remove contents
        for item in build_dir.iterdir():
            if item.name != ".gitkeep":
                if item.is_dir():
                    shutil.rmtree(item)
                else:
                    item.unlink()
        
        # Restore .gitkeep if it existed
        if has_gitkeep:
            gitkeep.touch()
        
        logger.info("Build directory cleaned")
        return True


def create_parser() -> argparse.ArgumentParser:
    """Create the argument parser for the CLI."""
    parser = argparse.ArgumentParser(
        prog="plantuml-runner",
        description="PlantUML Rust Golden Test Runner",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s generate --type class
  %(prog)s compare --verbose
  %(prog)s test --type sequence --fail-fast
  %(prog)s fetch-samples --count 5
  %(prog)s init
  %(prog)s clean
""",
    )
    
    parser.add_argument(
        "-c", "--config",
        type=Path,
        help="Path to configuration file (default: config.yaml in script directory)",
    )
    parser.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="Enable verbose output",
    )
    
    subparsers = parser.add_subparsers(dest="command", help="Available commands")
    
    # Generate command
    gen_parser = subparsers.add_parser(
        "generate",
        help="Generate expected SVGs from PlantUML sources",
    )
    gen_parser.add_argument(
        "-t", "--type",
        dest="diagram_type",
        help="Process only this diagram type",
    )
    
    # Compare command
    cmp_parser = subparsers.add_parser(
        "compare",
        help="Compare Rust-generated SVGs against expected",
    )
    cmp_parser.add_argument(
        "-t", "--type",
        dest="diagram_type",
        help="Compare only this diagram type",
    )
    cmp_parser.add_argument(
        "--fail-fast",
        action="store_true",
        help="Stop on first failure",
    )
    
    # Test command
    test_parser = subparsers.add_parser(
        "test",
        help="Run full test pipeline (generate + compare + report)",
    )
    test_parser.add_argument(
        "-t", "--type",
        dest="diagram_type",
        help="Test only this diagram type",
    )
    test_parser.add_argument(
        "--fail-fast",
        action="store_true",
        help="Stop on first failure",
    )
    test_parser.add_argument(
        "-o", "--output",
        dest="output_dir",
        help="Output directory for reports",
    )
    
    # Fetch-samples command
    fetch_parser = subparsers.add_parser(
        "fetch-samples",
        help="Download sample diagrams from PlantUML repository",
    )
    fetch_parser.add_argument(
        "-t", "--type",
        dest="diagram_type",
        help="Fetch only this diagram type",
    )
    fetch_parser.add_argument(
        "-n", "--count",
        type=int,
        default=10,
        help="Maximum number of samples per diagram type (default: 10)",
    )
    
    # Init command
    init_parser = subparsers.add_parser(
        "init",
        help="Initialize test infrastructure",
    )
    init_parser.add_argument(
        "--repo-url",
        help="Custom repository URL for samples",
    )
    
    # Clean command
    subparsers.add_parser(
        "clean",
        help="Remove build directory contents",
    )
    
    return parser


def main() -> int:
    """Main entry point for the CLI."""
    parser = create_parser()
    args = parser.parse_args()
    
    if not args.command:
        parser.print_help()
        return 0
    
    # Create runner with config
    runner = PlantUMLRunner(config_path=args.config)
    
    # Set log level
    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)
    
    # Execute command
    try:
        if args.command == "generate":
            success = runner.generate(
                diagram_type=getattr(args, "diagram_type", None),
                verbose=args.verbose,
            )
            return 0 if success else 1
        
        elif args.command == "compare":
            report = runner.compare(
                diagram_type=getattr(args, "diagram_type", None),
                verbose=args.verbose,
                fail_fast=getattr(args, "fail_fast", False),
            )
            return 0 if report.summary["failed"] == 0 else 1
        
        elif args.command == "test":
            return runner.test(
                diagram_type=getattr(args, "diagram_type", None),
                verbose=args.verbose,
                fail_fast=getattr(args, "fail_fast", False),
                output_dir=getattr(args, "output_dir", None),
            )
        
        elif args.command == "fetch-samples":
            success = runner.fetch_samples(
                diagram_type=getattr(args, "diagram_type", None),
                count=getattr(args, "count", 10),
                verbose=args.verbose,
            )
            return 0 if success else 1
        
        elif args.command == "init":
            success = runner.init(
                repo_url=getattr(args, "repo_url", None),
                verbose=args.verbose,
            )
            return 0 if success else 1
        
        elif args.command == "clean":
            success = runner.clean(verbose=args.verbose)
            return 0 if success else 1
        
        else:
            parser.print_help()
            return 1
    
    except KeyboardInterrupt:
        logger.info("\nInterrupted by user")
        return 130
    except Exception as e:
        logger.exception(f"Error: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
