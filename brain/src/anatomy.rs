//! Match each region to the part of a human brain that does the most similar job.
//!
//! Real brain functions use networks, and many use both halves. These are simplified matches, not scientific claims.

use crate::solid::{Spot, at};

#[derive(Clone, Copy, Debug, Eq, Ord, PartialEq, PartialOrd)]
pub enum Lobe {
    Frontal,
    Parietal,
    Temporal,
    Occipital,
    Cerebellum,
    Brainstem,
    Deep,
}

pub struct Part {
    pub id: &'static str,
    pub name: &'static str,
    pub lobe: Lobe,
    /// 1 for the left half and -1 for the right.
    pub side: f32,
    /// On the left half, a point that the region's surface point is toward. For a deep part, this is a direction.
    pub toward: Spot,
    /// On the left half, the real place inside the brain. Only parts that can't be seen from outside have one.
    pub core: Option<Spot>,
    pub why: &'static str,
}

const LEFT: f32 = 1.0;
const RIGHT: f32 = -1.0;

const fn outer(id: &'static str, name: &'static str, lobe: Lobe, side: f32, toward: Spot, why: &'static str) -> Part {
    Part { id, name, lobe, side, toward, core: None, why }
}

#[rustfmt::skip]
const fn inner(id: &'static str, name: &'static str, lobe: Lobe, side: f32, core: Spot, toward: Spot, why: &'static str) -> Part {
    Part { id, name, lobe, side, toward, core: Some(core), why }
}

#[rustfmt::skip]
pub const PARTS: [Part; 24] = [
    outer("Telos", "left frontal pole", Lobe::Frontal, LEFT, at(-0.85, 0.12, 0.20),
        "It keeps a main goal in mind while other goals are worked on."),
    outer("Odyssey", "left dorsolateral prefrontal cortex", Lobe::Frontal, LEFT, at(-0.55, 0.48, 0.48),
        "It helps plan steps and keep track of them."),
    outer("Kairos", "left supplementary motor area", Lobe::Frontal, LEFT, at(-0.16, 0.80, 0.12),
        "Studies of timing consistently find it active."),
    inner("Cortex", "left hippocampus", Lobe::Deep, LEFT, at(-0.04, -0.25, 0.28), at(0.10, -0.15, 1.0),
        "It helps form new memories and bring them back."),
    outer("Kosmos", "right entorhinal cortex", Lobe::Temporal, RIGHT, at(-0.20, -0.60, 0.26),
        "It helps map places, and may help map ideas too."),
    outer("Noesis", "right cerebellum", Lobe::Cerebellum, RIGHT, at(0.58, -0.58, 0.50),
        "It predicts what an action will cause."),
    inner("Synapse", "left thalamus", Lobe::Deep, LEFT, at(0.04, 0.04, 0.09), at(0.16, 1.0, 0.36),
        "It relays signals between many other parts."),
    outer("Aisthesis", "right primary visual cortex", Lobe::Occipital, RIGHT, at(0.90, 0.03, 0.12),
        "It is the first part of the cortex to process what the eyes see."),
    outer("Oracle", "left anterior temporal lobe", Lobe::Temporal, LEFT, at(-0.58, -0.36, 0.44),
        "It helps store general knowledge about the world."),
    inner("Chimera", "right striatum", Lobe::Deep, RIGHT, at(-0.20, 0.06, 0.15), at(-0.22, 0.30, 1.0),
        "It helps choose between options using their past rewards."),
    inner("Phronesis", "right anterior cingulate cortex", Lobe::Deep, RIGHT, at(-0.42, 0.22, 0.06), at(-0.35, 1.0, 0.22),
        "It may help weigh rewards against effort. Scientists still debate this."),
    outer("Axiom", "right dorsolateral prefrontal cortex", Lobe::Frontal, RIGHT, at(-0.50, 0.50, 0.50),
        "It may check whether a memory is right. Scientists still debate this."),
    outer("Praxis", "left primary motor cortex", Lobe::Frontal, LEFT, at(-0.08, 0.56, 0.58),
        "It sends the signals that carry out movements."),
    outer("Eidos", "right lateral occipital cortex", Lobe::Occipital, RIGHT, at(0.66, 0.02, 0.50),
        "It recognizes the shapes of objects."),
    outer("Hermes", "Broca's area (left inferior frontal gyrus)", Lobe::Frontal, LEFT, at(-0.56, 0.00, 0.52),
        "It helps turn thoughts into language."),
    inner("Aesthesis", "right anterior insula", Lobe::Deep, RIGHT, at(-0.26, -0.02, 0.40), at(-0.18, 0.12, 1.0),
        "Across the senses, it was the most consistently active part when people judged beauty."),
    inner("Evolution", "midbrain dopamine centers", Lobe::Brainstem, LEFT, at(0.18, -0.38, 0.03), at(-1.0, -0.8, 0.10),
        "They signal when a result is better or worse than expected, which drives learning."),
    outer("Sisyphus", "left cerebellum", Lobe::Cerebellum, LEFT, at(0.72, -0.60, 0.42),
        "It makes a skill smoother through practice."),
    outer("Capillary", "right supramarginal gyrus", Lobe::Parietal, RIGHT, at(0.22, 0.26, 0.72),
        "It is in a wider area, on both sides, that is active when people copy actions."),
    outer("Shakespeare", "left superior parietal lobule", Lobe::Parietal, LEFT, at(0.42, 0.70, 0.26),
        "It is in a wider area, on both sides, that is active when people imagine shapes turning."),
    outer("Metron", "right intraparietal sulcus", Lobe::Parietal, RIGHT, at(0.46, 0.56, 0.42),
        "It helps compare numbers and amounts."),
    inner("Homeostasis", "hypothalamus", Lobe::Deep, LEFT, at(-0.06, -0.14, 0.05), at(-0.10, -1.0, 0.22),
        "It keeps the body's temperature, energy and water in balance."),
    outer("Psychotic", "right anterior superior temporal gyrus", Lobe::Temporal, RIGHT, at(-0.34, -0.24, 0.66),
        "It was active when people made sudden connections between distant ideas."),
    outer("Alchemy", "left angular gyrus", Lobe::Parietal, LEFT, at(0.52, 0.22, 0.56),
        "It may help combine ideas into a new meaning. Scientists still debate this."),
];

pub fn part(id: &str) -> Option<&'static Part> {
    PARTS.iter().find(|part| part.id == id)
}
