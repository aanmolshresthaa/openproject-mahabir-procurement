# frozen_string_literal: true

require_relative "lib/open_project/mahabir_procurement/version"

Gem::Specification.new do |spec|
  spec.name = "openproject-mahabir-procurement"
  spec.version = OpenProject::MahabirProcurement::VERSION
  spec.authors = ["Mahavir Shree International"]
  spec.homepage = "https://github.com/Notblup/openproject-mahabir-procurement"
  spec.summary = "Procurement requests for Mahavir Shree International"
  spec.description = "An OpenProject Rails engine and Angular module for procurement. " \
                     "Requires OpenProject core to run."
  spec.license = "GPL-3.0-only"
  spec.add_dependency "jwt", "~> 3.1"
  spec.add_dependency "rubyzip", ">= 2.3", "< 4"
  spec.require_paths = ["lib"]
  spec.files = Dir.chdir(__dir__) do
    Dir["{lib,app,frontend}/**/*"].select { |path| File.file?(path) } +
      %w[config/routes.rb README.md CHANGELOG.md LICENSE.md package.json]
  end
end
