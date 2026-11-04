# frozen_string_literal: true

module OpenProject
  module MahabirProcurement
    class Engine < ::Rails::Engine
      engine_name :openproject_mahabir_procurement

      include OpenProject::Plugins::ActsAsOpEngine

      # Provisional development target, not a claim of verified compatibility.
      register "openproject-mahabir-procurement",
               requires_openproject: "= 17.0.2" do
        # Add reviewed integration points here as features are implemented.
      end
    end
  end
end
