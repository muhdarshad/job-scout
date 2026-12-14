// Shared ranking weights for the unit and render tests (a small version of the defaults).
export const RANKING = {
  skills:{max_points:40, skills_for_full_points:3},
  seniority:[{label:'Senior', patterns:['senior','lead'], multiplier:0.2}],
  language:{english_only:10, basic_german:10, german_mentioned:7, fluent_german:0},
  industry:{tiers:[{label:'Aerospace', terms:['aerospace'], points:10}], other:4},
  location:{tiers:[{label:'NRW', terms:['cologne','köln'], points:10}, {label:'Cities', terms:['berlin'], points:6}], other_germany:4, unknown:4, outside_germany:0},
  contract:{permanent:10, fixed_term:5, part_time:0},
};
