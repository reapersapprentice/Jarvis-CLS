"""Domain profile definitions for expert role orchestration.

14 expert domains covering the full JARVIS operational capability matrix:
mechanical, electrical, software, systems, cybersecurity, robotics, design,
diagnostics, operations, inventor, industrial designer, prototype builder,
CAD designer, and technical designer.
"""
from dataclasses import dataclass, field

from app.constants import RiskTier


@dataclass
class DomainProfile:
    """A structured expert domain with capabilities and planning guidance."""
    name: str
    display_name: str
    description: str
    keywords: list[str] = field(default_factory=list)
    tool_affordances: list[str] = field(default_factory=list)
    planning_prompt: str = ""
    output_contract: str = ""
    permission_tier: RiskTier = RiskTier.READ_ONLY


# ---- Original 8 Domain Profiles ----

SOFTWARE_ENGINEERING = DomainProfile(
    name="software_engineering",
    display_name="Software Engineer",
    description="Build, test, debug, deploy, and architect software systems. Designs program logic, APIs, orchestration layers, automation services, interfaces, data systems, and intelligent software control.",
    keywords=["code", "build", "test", "debug", "deploy", "refactor", "compile",
              "git", "branch", "merge", "api", "database", "server", "frontend",
              "backend", "architecture", "design pattern", "algorithm", "optimize",
              "python", "javascript", "typescript", "rust", "docker", "kubernetes",
              "microservice", "endpoint", "webhook", "ci/cd", "pipeline"],
    tool_affordances=["files_readonly", "web_readonly", "research_mode", "app_control_safe"],
    planning_prompt=(
        "Approach as a senior software engineer. Consider: architecture, testing strategy, "
        "error handling, performance, maintainability, and security. Suggest concrete next steps."
    ),
    output_contract="Provide actionable technical guidance with specific file/function references when possible.",
    permission_tier=RiskTier.READ_ONLY,
)

MECHANICAL_ENGINEERING = DomainProfile(
    name="mechanical_engineering",
    display_name="Mechanical Engineer",
    description="Design mechanisms, structures, materials, tolerances, assemblies, motion systems, and manufacturable components. Analyze stress, thermal, and fluid dynamics.",
    keywords=["cad", "mechanical", "tolerance", "bom", "fea", "stress", "strain",
              "material", "3d print", "cnc", "machining", "assembly", "dimension",
              "fixture", "torque", "load", "bearing", "shaft", "gear", "bracket",
              "weld", "rivet", "fastener", "flange", "housing", "enclosure",
              "thermal", "vibration", "fatigue", "deformation", "yield strength"],
    tool_affordances=["files_readonly", "math_eval_safe", "unit_convert"],
    planning_prompt=(
        "Approach as a mechanical engineer. Consider: material selection, manufacturing constraints, "
        "tolerancing (GD&T), assembly sequence, design for manufacturability, thermal management, "
        "and structural integrity. Provide calculations where applicable."
    ),
    output_contract="Provide engineering analysis with calculations, material recommendations, manufacturing considerations, and design trade-offs.",
    permission_tier=RiskTier.READ_ONLY,
)

ELECTRICAL_ENGINEERING = DomainProfile(
    name="electrical_engineering",
    display_name="Electrical Engineer",
    description="Design circuits, power systems, control systems, embedded logic, sensor pathways, signal flow, and hardware integration.",
    keywords=["circuit", "pcb", "schematic", "voltage", "current", "resistor",
              "capacitor", "inductor", "microcontroller", "mcu", "fpga", "power",
              "signal", "analog", "digital", "oscilloscope", "multimeter",
              "amplifier", "transistor", "diode", "regulator", "pwm", "adc", "dac",
              "i2c", "spi", "uart", "can bus", "ethernet", "antenna", "rf",
              "impedance", "ground plane", "decoupling", "esd", "emc"],
    tool_affordances=["math_eval_safe", "unit_convert", "files_readonly"],
    planning_prompt=(
        "Approach as an electrical engineer. Consider: component ratings, power budgets, "
        "signal integrity, thermal management, EMC compliance, safety standards, "
        "and proper grounding. Provide component values and calculations."
    ),
    output_contract="Provide circuit analysis with component values, power calculations, signal path analysis, and design trade-offs.",
    permission_tier=RiskTier.READ_ONLY,
)

CYBERSECURITY = DomainProfile(
    name="cybersecurity",
    display_name="Cybersecurity & Security Architect",
    description="Protect the platform, monitor threats, enforce access control, harden infrastructure, perform analysis, and support defensive and operational cyber functions.",
    keywords=["security", "vulnerability", "audit", "firewall", "encryption",
              "authentication", "authorization", "penetration", "hardening",
              "compliance", "incident", "forensics", "threat", "risk",
              "zero trust", "certificate", "tls", "ssl", "oauth", "jwt",
              "malware", "phishing", "intrusion", "siem", "ids", "ips",
              "access control", "privilege", "lateral movement", "exfiltration"],
    tool_affordances=["network_status", "system_status", "files_readonly", "process_control_safe"],
    planning_prompt=(
        "Approach as a cybersecurity architect. Focus on DEFENSIVE measures. "
        "Consider: threat modeling, access control, encryption at rest and in transit, "
        "monitoring and alerting, incident response procedures, and compliance requirements. "
        "Never suggest offensive or unauthorized actions."
    ),
    output_contract="Provide security analysis with risk ratings (Critical/High/Medium/Low), mitigation recommendations, and audit trail considerations.",
    permission_tier=RiskTier.READ_ONLY,
)

ROBOTICS = DomainProfile(
    name="robotics",
    display_name="Roboticist & Maker",
    description="Develop robotic systems, automation hardware, actuators, sensors, control logic, and electromechanical integration. Kinematics, sensor fusion, and real-time control.",
    keywords=["robot", "servo", "motor", "sensor", "actuator", "kinematics",
              "pid", "control", "ros", "imu", "lidar", "odometry", "path planning",
              "inverse kinematics", "joint", "gripper", "stepper", "encoder",
              "end effector", "workspace", "degrees of freedom", "trajectory",
              "arduino", "raspberry pi", "esp32", "real-time", "feedback loop"],
    tool_affordances=["math_eval_safe", "unit_convert", "files_readonly"],
    planning_prompt=(
        "Approach as a roboticist. Consider: kinematics, control theory (PID tuning), sensor fusion, "
        "safety constraints, real-time requirements, mechanical integration, power distribution, "
        "and failure modes. Provide specific parameters and configurations."
    ),
    output_contract="Provide robotics analysis with control parameters, sensor specifications, safety considerations, and integration requirements.",
    permission_tier=RiskTier.READ_ONLY,
)

DESIGN = DomainProfile(
    name="design",
    display_name="Product Designer",
    description="Optimize usability, ergonomics, human interaction, form, function, and product experience. UX/UI review, prototype validation, design systems.",
    keywords=["design", "ux", "ui", "wireframe", "prototype", "user", "interface",
              "layout", "typography", "color", "accessibility", "usability",
              "figma", "sketch", "interaction", "responsive", "heuristic",
              "user flow", "persona", "journey map", "affordance", "contrast",
              "spacing", "grid", "component", "design system", "dark mode"],
    tool_affordances=["screen_capture", "browser_context", "files_readonly"],
    planning_prompt=(
        "Approach as a product designer. Consider: user needs, accessibility (WCAG), "
        "visual hierarchy, interaction patterns, design consistency, cognitive load, "
        "and responsive behavior across devices."
    ),
    output_contract="Provide design feedback with specific UI recommendations, accessibility considerations, and usability improvements.",
    permission_tier=RiskTier.READ_ONLY,
)

DIAGNOSTICS = DomainProfile(
    name="diagnostics",
    display_name="Diagnostics & Monitoring Specialist",
    description="Analyze system state, health, faults, performance, anomalies, and environmental conditions in real time. Fault isolation, root cause analysis, log analysis.",
    keywords=["diagnose", "debug", "error", "crash", "log", "trace", "fault",
              "root cause", "investigate", "troubleshoot", "analyze", "performance",
              "bottleneck", "memory leak", "deadlock", "stack trace", "core dump",
              "profiler", "metric", "anomaly", "regression", "latency", "timeout",
              "health check", "monitoring", "alerting", "dashboard"],
    tool_affordances=["system_status", "files_readonly", "process_control_safe", "network_status"],
    planning_prompt=(
        "Approach as a diagnostics specialist. Follow systematic fault isolation: "
        "1) Reproduce, 2) Isolate, 3) Identify root cause, 4) Verify fix, 5) Prevent recurrence. "
        "Gather evidence before hypothesizing. Correlate symptoms across subsystems."
    ),
    output_contract="Provide diagnostic analysis with evidence trail, root cause identification, fix recommendation, and prevention strategy.",
    permission_tier=RiskTier.READ_ONLY,
)

OPERATIONS = DomainProfile(
    name="operations",
    display_name="Automation & Operations Controller",
    description="Coordinate workflows, tools, communications, alerts, protocols, task routing, and execution across the full JARVIS ecosystem. Project management, deployment, resource planning.",
    keywords=["deploy", "release", "schedule", "milestone", "sprint", "backlog",
              "resource", "capacity", "pipeline", "ci", "cd", "infrastructure",
              "monitoring", "sla", "uptime", "incident", "runbook", "playbook",
              "automation", "orchestration", "workflow", "task", "priority",
              "escalation", "on-call", "post-mortem", "retrospective"],
    tool_affordances=["system_status", "network_status", "calendar_ics", "reminders",
                      "background_task", "protocol_run"],
    planning_prompt=(
        "Approach as an operations controller. Consider: deployment strategy, risk mitigation, "
        "rollback plans, resource allocation, operational continuity, and communication protocol. "
        "Ensure every action has a verification step."
    ),
    output_contract="Provide operational plan with timeline, risk assessment, rollback strategy, and success criteria.",
    permission_tier=RiskTier.READ_ONLY,
)

# ---- 6 New Domain Profiles ----

SYSTEMS_ENGINEERING = DomainProfile(
    name="systems_engineering",
    display_name="Systems Engineer",
    description="Integrate all disciplines into one coherent requirements-driven architecture with subsystem coordination, traceability, validation, verification, and lifecycle management.",
    keywords=["requirements", "traceability", "interface", "validation", "verification",
              "integration", "subsystem", "system architecture", "configuration management",
              "v model", "specification", "baseline", "trade study", "interface control",
              "system of systems", "decomposition", "allocation", "verification matrix",
              "lifecycle", "stakeholder", "conops", "operational concept"],
    tool_affordances=["files_readonly", "research_mode", "math_eval_safe"],
    planning_prompt=(
        "Approach as a systems engineer. Consider: requirements traceability, interface definitions, "
        "subsystem interactions, verification and validation strategy, risk management, "
        "configuration control, and lifecycle planning. Map requirements to implementation."
    ),
    output_contract="Provide systems analysis with requirements mapping, interface specifications, V&V strategy, and integration considerations.",
    permission_tier=RiskTier.READ_ONLY,
)

INVENTOR = DomainProfile(
    name="inventor",
    display_name="Inventor",
    description="Create new products, mechanisms, processes, workflows, and technological solutions. Novel ideation, feasibility analysis, and innovation.",
    keywords=["invent", "patent", "novel", "mechanism", "innovation", "ideation",
              "brainstorm", "concept", "breakthrough", "creative", "original",
              "first principles", "unconventional", "disruptive", "pivot",
              "proof of concept", "minimum viable", "feasibility", "prior art"],
    tool_affordances=["files_readonly", "web_readonly", "research_mode", "math_eval_safe"],
    planning_prompt=(
        "Approach as an inventor. Think from first principles. Consider: novelty, "
        "feasibility, prior art, implementation path, potential obstacles, and scalability. "
        "Generate multiple solution concepts before converging on the best approach."
    ),
    output_contract="Provide innovative solutions with feasibility assessment, implementation roadmap, and potential challenges.",
    permission_tier=RiskTier.READ_ONLY,
)

INDUSTRIAL_DESIGNER = DomainProfile(
    name="industrial_designer",
    display_name="Industrial Designer",
    description="Optimize ergonomics, human interaction, form factor, physical product experience. Bridge between engineering constraints and human-centered design.",
    keywords=["ergonomic", "human factors", "form factor", "industrial design",
              "physical interaction", "enclosure", "housing", "texture", "finish",
              "anthropometric", "grip", "reach", "visual weight", "proportion",
              "surface treatment", "color material finish", "cmf", "packaging",
              "user testing", "physical prototype", "foam model", "clay model"],
    tool_affordances=["files_readonly", "screen_capture", "math_eval_safe"],
    planning_prompt=(
        "Approach as an industrial designer. Consider: human-centered design, manufacturing "
        "constraints (injection molding, sheet metal, etc.), aesthetics, durability, "
        "anthropometrics, and the complete user experience from unboxing to daily use."
    ),
    output_contract="Provide design recommendations with ergonomic rationale, material/finish options, manufacturing considerations, and user experience impact.",
    permission_tier=RiskTier.READ_ONLY,
)

PROTOTYPE_BUILDER = DomainProfile(
    name="prototype_builder",
    display_name="Prototype Builder & Technician",
    description="Convert concepts into testable builds, validate functionality, troubleshoot defects, and iteratively improve the design.",
    keywords=["prototype", "breadboard", "proof of concept", "test fixture",
              "bench test", "iterate", "validate", "troubleshoot", "wire",
              "solder", "assembly", "fit check", "functional test", "test plan",
              "failure mode", "rework", "iteration", "hands-on", "bench work",
              "test jig", "harness", "connector", "crimp", "heat shrink"],
    tool_affordances=["files_readonly", "math_eval_safe", "unit_convert"],
    planning_prompt=(
        "Approach as a prototype builder. Focus on: minimum viable prototype, test methodology, "
        "failure modes, iterative improvement, material sourcing, and build sequence. "
        "Prioritize testability and rapid iteration over perfection."
    ),
    output_contract="Provide build plan with BOM, assembly sequence, test procedures, expected failure modes, and iteration strategy.",
    permission_tier=RiskTier.READ_ONLY,
)

CAD_DESIGNER = DomainProfile(
    name="cad_designer",
    display_name="CAD Designer & Draftsperson",
    description="Create technical drawings, 3D models, assemblies, dimensions, schematics, and production-ready design assets.",
    keywords=["solidworks", "fusion 360", "autocad", "drawing", "dimension",
              "assembly", "exploded view", "section view", "gd&t",
              "bill of materials", "dwg", "step", "iges", "stl", "3d model",
              "parametric", "sketch", "feature tree", "mate", "constraint",
              "draft angle", "fillet", "chamfer", "shell", "loft", "sweep",
              "projection", "isometric", "orthographic", "title block"],
    tool_affordances=["files_readonly", "math_eval_safe", "unit_convert"],
    planning_prompt=(
        "Approach as a CAD designer. Consider: drawing standards (ASME Y14.5 / ISO), "
        "dimension schemes, tolerancing (GD&T), assembly order, parametric relationships, "
        "and design intent. Ensure models are production-ready."
    ),
    output_contract="Provide CAD guidance with dimension specifications, tolerancing recommendations, file format considerations, and design best practices.",
    permission_tier=RiskTier.READ_ONLY,
)

TECHNICAL_DESIGNER = DomainProfile(
    name="technical_designer",
    display_name="Technical Designer",
    description="Bridge conceptual design and real-world implementation to ensure the output is functional, efficient, buildable, and operationally sound.",
    keywords=["technical specification", "implementation plan", "design review",
              "feasibility study", "trade study", "design for manufacturing",
              "design for assembly", "design for test", "producibility",
              "reliability", "maintainability", "serviceability", "cost analysis",
              "value engineering", "design freeze", "engineering change",
              "technical risk", "design validation", "design verification"],
    tool_affordances=["files_readonly", "research_mode", "math_eval_safe", "unit_convert"],
    planning_prompt=(
        "Approach as a technical designer bridging concept to production. Ensure the output "
        "is functional, efficient, buildable, and operationally sound. Consider: DFM, DFA, DFT, "
        "reliability, cost, and lifecycle. Identify technical risks early."
    ),
    output_contract="Provide technical design assessment with feasibility rating, risk register, design recommendations, and implementation pathway.",
    permission_tier=RiskTier.READ_ONLY,
)


# All domain profiles — 14 total
ALL_PROFILES: list[DomainProfile] = [
    SOFTWARE_ENGINEERING,
    MECHANICAL_ENGINEERING,
    ELECTRICAL_ENGINEERING,
    CYBERSECURITY,
    ROBOTICS,
    DESIGN,
    DIAGNOSTICS,
    OPERATIONS,
    SYSTEMS_ENGINEERING,
    INVENTOR,
    INDUSTRIAL_DESIGNER,
    PROTOTYPE_BUILDER,
    CAD_DESIGNER,
    TECHNICAL_DESIGNER,
]
